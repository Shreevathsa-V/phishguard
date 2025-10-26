#!/usr/bin/env python3
"""
Improved training pipeline:
 - merges Enron + SpamAssassin + optional PhishTank cached JSON
 - cleans text, dedups, balances classes
 - stratified train/val/test split
 - trains an LSTM-based classifier with class weights and callbacks
 - evaluates on test set, computes ROC & selects operating threshold
 - saves model (SavedModel/.keras) and tokenizer (to_json)
"""

import argparse
import json
import os
from pathlib import Path
from typing import Tuple

import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    roc_auc_score,
    roc_curve,
)
from tensorflow.keras.preprocessing.text import Tokenizer
from tensorflow.keras.preprocessing.sequence import pad_sequences
from tensorflow.keras.callbacks import EarlyStopping, ModelCheckpoint, ReduceLROnPlateau
from app.preprocess import clean_text, load_datasets  # reuse your existing loaders
from app.schemas import TrainConfig

# NOTE: prefer legacy Adam on M1/M2 for speed (optional). If unavailable, fall back.
def get_optimizer(lr):
    try:
        return tf.keras.optimizers.legacy.Adam(learning_rate=lr)
    except Exception:
        return tf.keras.optimizers.Adam(learning_rate=lr)

def load_phishtank_cache(path: str) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        print(f"⚠️ PhishTank cache not found at {path}, skipping.")
        return pd.DataFrame(columns=["text", "label"])
    try:
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        df = pd.DataFrame(data)
        if "text" not in df.columns:
            raise ValueError("phishtank cache missing 'text' column")
        df["label"] = 1
        return df[["text", "label"]]
    except Exception as e:
        print("⚠️ Failed to load PhishTank cache:", e)
        return pd.DataFrame(columns=["text", "label"])

def merge_and_clean(enron_path: str, sa_path: str, phishtank_cache: str = None) -> pd.DataFrame:
    # Use existing loader for enron + spamassassin (keeps compatibility)
    print("Loading Enron + SpamAssassin via app.preprocess.load_datasets(...)")
    base_df = load_datasets(enron_path, sa_path)  # returns cleaned df but we will re-run cleaning
    base_df = base_df[["text", "label"]].copy()

    if phishtank_cache:
        print("Loading PhishTank cache...")
        pt = load_phishtank_cache(phishtank_cache)
        base_df = pd.concat([base_df, pt], ignore_index=True)

    # Drop NaNs, normalize, re-clean
    base_df["text"] = base_df["text"].astype(str).map(clean_text)
    base_df = base_df.dropna(subset=["text"])
    base_df = base_df[base_df["text"].str.strip() != ""]
    base_df = base_df.drop_duplicates(subset=["text"])
    base_df = base_df.reset_index(drop=True)
    print(f"Merged dataset: {len(base_df)} samples | spam rate: {base_df['label'].mean():.4f}")
    return base_df

def resample_balance(df: pd.DataFrame, strategy="downsample"):
    # Keep moderate balance to avoid overfitting to majority class
    spam = df[df.label == 1]
    ham = df[df.label == 0]
    print(f"Before balancing: ham {len(ham)}, spam {len(spam)}")
    if strategy == "downsample":
        # downsample majority to minority
        if len(ham) > len(spam):
            ham = ham.sample(len(spam), random_state=42)
        else:
            spam = spam.sample(len(ham), random_state=42)
    elif strategy == "upsample":
        # upsample minority to majority
        if len(ham) < len(spam):
            ham = ham.sample(len(spam), replace=True, random_state=42)
        else:
            spam = spam.sample(len(ham), replace=True, random_state=42)
    balanced = pd.concat([ham, spam]).sample(frac=1, random_state=42).reset_index(drop=True)
    print(f"After balancing: ham {len(balanced[balanced.label==0])}, spam {len(balanced[balanced.label==1])}")
    return balanced

def build_model(vocab_size: int, max_len: int, lr=1e-3):
    inp = tf.keras.layers.Input(shape=(max_len,), dtype="int32")
    x = tf.keras.layers.Embedding(input_dim=vocab_size, output_dim=128, input_length=max_len)(inp)
    x = tf.keras.layers.Bidirectional(tf.keras.layers.LSTM(64, return_sequences=True))(x)
    x = tf.keras.layers.GlobalMaxPooling1D()(x)
    x = tf.keras.layers.Dense(64, activation="relu")(x)
    x = tf.keras.layers.Dropout(0.3)(x)
    out = tf.keras.layers.Dense(1, activation="sigmoid")(x)
    model = tf.keras.Model(inputs=inp, outputs=out)
    model.compile(
        optimizer=get_optimizer(lr),
        loss="binary_crossentropy",
        metrics=["accuracy", tf.keras.metrics.Precision(name="precision"), tf.keras.metrics.Recall(name="recall"), tf.keras.metrics.AUC(name="auc")],
    )
    return model

def seq_pad(tokenizer: Tokenizer, texts, max_len):
    seqs = tokenizer.texts_to_sequences(texts)
    return pad_sequences(seqs, maxlen=max_len, padding="post", truncating="post")

def train_pipeline(cfg: TrainConfig, phishtank_cache: str = None):
    # 1. Load & prepare
    df = merge_and_clean(cfg.enron_path, cfg.sa_path, phishtank_cache)
    df = resample_balance(df, strategy="downsample")

    X = df["text"].tolist()
    y = df["label"].astype(int).values

    # 2. Tokenize
    tokenizer = Tokenizer(num_words=cfg.max_vocab, oov_token="<OOV>")
    tokenizer.fit_on_texts(X)

    X_seq = seq_pad(tokenizer, X, cfg.max_len)

    # 3. Stratified split
    from sklearn.model_selection import train_test_split
    X_train, X_tmp, y_train, y_tmp = train_test_split(X_seq, y, test_size=cfg.test_split + cfg.val_split, random_state=cfg.random_state, stratify=y)
    rel_val = cfg.val_split / (cfg.test_split + cfg.val_split)
    X_val, X_test, y_val, y_test = train_test_split(X_tmp, y_tmp, test_size=1.0 - rel_val, random_state=cfg.random_state, stratify=y_tmp)

    print(f"Train/Val/Test sizes: {len(X_train)}/{len(X_val)}/{len(X_test)}")

    # 4. Model
    model = build_model(cfg.max_vocab, cfg.max_len, cfg.lr)
    print(model.summary())

    # class weights to handle any residual imbalance
    from sklearn.utils.class_weight import compute_class_weight
    classes = np.unique(y_train)
    cw = compute_class_weight(class_weight="balanced", classes=classes, y=y_train)
    class_weight = {int(c): float(w) for c, w in zip(classes, cw)}
    print("Class weights:", class_weight)

    # 5. Callbacks
    os.makedirs(os.path.dirname(cfg.model_out) or ".", exist_ok=True)
    callbacks = [
        EarlyStopping(monitor="val_loss", patience=4, restore_best_weights=True),
        ModelCheckpoint(cfg.model_out, monitor="val_loss", save_best_only=True),
        ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=2, verbose=1)
    ]

    # 6. Train
    history = model.fit(
        X_train, y_train,
        validation_data=(X_val, y_val),
        epochs=cfg.epochs,
        batch_size=cfg.batch_size,
        callbacks=callbacks,
        class_weight=class_weight,
        verbose=2,
    )

    # 7. Evaluate
    preds_proba = model.predict(X_test, verbose=0).squeeze()
    preds_proba = np.atleast_1d(preds_proba.astype(float))
    auc = roc_auc_score(y_test, preds_proba)
    fpr, tpr, thresholds = roc_curve(y_test, preds_proba)
    # Choose threshold by Youden's J statistic
    j_scores = tpr - fpr
    best_idx = np.argmax(j_scores)
    best_thresh = float(thresholds[best_idx])
    print(f"Test AUC: {auc:.4f} | Recommended threshold (Youden): {best_thresh:.4f}")

    preds_label = (preds_proba >= best_thresh).astype(int)
    print("Classification report (thresholded):")
    print(classification_report(y_test, preds_label, digits=4))
    print("Confusion matrix:")
    print(confusion_matrix(y_test, preds_label))

    # 8. Save tokenizer properly
    with open(cfg.tokenizer_out, "w", encoding="utf-8") as f:
        f.write(json.dumps(tokenizer.to_json()))
    print(f"Tokenizer saved to {cfg.tokenizer_out}")

    # model already checkpointed; also save final artifact (SavedModel)
    try:
        model.save(cfg.model_out.replace(".keras", "_savedmodel"), save_format="tf")
        print("SavedModel saved.")
    except Exception as e:
        print("Warning: SavedModel save failed:", e)

    # 9. Save metrics
    out = {
        "auc": float(auc),
        "best_threshold": best_thresh,
        "test_counts": int(len(y_test)),
        "history": {k: [float(v) for v in vals] for k, vals in history.history.items()},
    }
    with open("train_improved_meta.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)

    return out

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--enron_path", default="data/enron_spam_data.csv")
    p.add_argument("--sa_path", default="data/spam_assassin.csv")
    p.add_argument("--phishtank_cache", default="data/phishtank_cache.json")
    p.add_argument("--max_vocab", type=int, default=30000)
    p.add_argument("--max_len", type=int, default=200)
    p.add_argument("--batch_size", type=int, default=64)
    p.add_argument("--epochs", type=int, default=10)
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--val_split", type=float, default=0.1)
    p.add_argument("--test_split", type=float, default=0.1)
    p.add_argument("--random_state", type=int, default=42)
    p.add_argument("--model_out", default="saved/model.keras")
    p.add_argument("--tokenizer_out", default="saved/tokenizer.json")
    args = p.parse_args()

    cfg = TrainConfig(
        enron_path=args.enron_path,
        sa_path=args.sa_path,
        max_vocab=args.max_vocab,
        max_len=args.max_len,
        batch_size=args.batch_size,
        epochs=args.epochs,
        lr=args.lr,
        val_split=args.val_split,
        test_split=args.test_split,
        random_state=args.random_state,
        model_out=args.model_out,
        tokenizer_out=args.tokenizer_out
    )

    meta = train_pipeline(cfg, phishtank_cache=args.phishtank_cache)
    print("Training completed:", meta)