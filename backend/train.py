import argparse
import os
import json
import numpy as np
import tensorflow as tf
import requests
import pandas as pd
import time
import random
from tensorflow.keras.preprocessing.text import Tokenizer
from tensorflow.keras.preprocessing.sequence import pad_sequences
from tensorflow.keras.callbacks import EarlyStopping, ModelCheckpoint, TensorBoard
from sklearn.metrics import classification_report, confusion_matrix
from app.schemas import TrainConfig
from app.preprocess import load_datasets, clean_text, split_xy
import datetime

def save_tokenizer(tokenizer, out_path):
    with open(out_path, "w") as f:
        f.write(json.dumps(tokenizer.to_json()))

def load_tokenizer(path):
    from tensorflow.keras.preprocessing.text import tokenizer_from_json
    with open(path, "r") as f:
        data = f.read()
    return tokenizer_from_json(data)

def build_model(vocab_size, max_len, lr=1e-3):
    model = tf.keras.Sequential([
        tf.keras.layers.Embedding(input_dim=vocab_size, output_dim=128, input_length=max_len),
        tf.keras.layers.Bidirectional(tf.keras.layers.LSTM(64, return_sequences=True)),
        tf.keras.layers.GlobalMaxPooling1D(),
        tf.keras.layers.Dense(64, activation="relu"),
        tf.keras.layers.Dropout(0.3),
        tf.keras.layers.Dense(1, activation="sigmoid"),
    ])
    model.compile(
        loss="binary_crossentropy",
        optimizer=tf.keras.optimizers.Adam(learning_rate=lr),
        metrics=[
            "accuracy",
            tf.keras.metrics.Precision(name="precision"),
            tf.keras.metrics.Recall(name="recall"),
            tf.keras.metrics.AUC(name="auc")
        ]
    )
    return model

def load_phishtank():
    """
    Load phishing URLs from PhishTank API with retry and caching.
    If API rate-limited (HTTP 429), falls back to cached data.
    """
    try:
        print("📥 Loading PhishTank data...")
        url = "https://data.phishtank.com/data/online-valid.json"
        headers = {
            "Accept": "application/json",
            "User-Agent": "PhishGuardTrainer/1.0",
        }

        cache_path = "data/phishtank_cache.json"
        retries = 3

        for attempt in range(retries):
            try:
                r = requests.get(url, headers=headers, timeout=30)
                if r.status_code == 200:
                    data = r.json()
                    with open(cache_path, "w") as f:
                        json.dump(data, f)
                    print(f"✅ Loaded {len(data)} phishing samples from PhishTank.")
                    return pd.DataFrame({
                        "text": [f"{e.get('url','')} {e.get('phish_detail_url','')}" for e in data],
                        "label": 1,
                    })
                elif r.status_code == 429:
                    print(f"⚠️ Rate limited by PhishTank (attempt {attempt+1}/{retries}). Retrying...")
                    time.sleep(random.randint(10, 30))  # wait before retry
                else:
                    print(f"⚠️ PhishTank returned {r.status_code}: {r.text[:200]}")
                    break
            except Exception as e:
                print("⚠️ Network error:", e)
                time.sleep(5)

        # fallback to cached data if available
        if os.path.exists(cache_path):
            print("📦 Using cached PhishTank data.")
            with open(cache_path, "r") as f:
                data = json.load(f)
            return pd.DataFrame({
                "text": [f"{e.get('url','')} {e.get('phish_detail_url','')}" for e in data],
                "label": 1,
            })

        print("⚠️ PhishTank data unavailable; continuing without it.")
        return pd.DataFrame(columns=["text", "label"])

    except Exception as e:
        print("⚠️ PhishTank load failed:", e)
        return pd.DataFrame(columns=["text", "label"])

def train_model(config: TrainConfig):
    print("Starting model training...")
    # 1. Load and prepare data
    df = load_datasets(config.enron_path, config.sa_path)
    phishtank_df = load_phishtank()
    if not phishtank_df.empty:
        df = pd.concat([df, phishtank_df], ignore_index=True)

    df["text"] = df["text"].apply(clean_text)
    (X_train, y_train), (X_val, y_val), (X_test, y_test) = split_xy(
        df,
        test_size=config.test_split,
        val_size=config.val_split,
        random_state=config.random_state
    )

    # 2. Tokenization
    tokenizer = Tokenizer(num_words=config.max_vocab, oov_token="<OOV>")
    tokenizer.fit_on_texts(X_train)
    save_tokenizer(tokenizer, config.tokenizer_out)

    def seq_pad(X): return pad_sequences(tokenizer.texts_to_sequences(X), maxlen=config.max_len, padding="post")

    X_train_pad = seq_pad(X_train)
    X_val_pad = seq_pad(X_val)
    X_test_pad = seq_pad(X_test)
    y_train = np.array(y_train)
    y_val = np.array(y_val)
    y_test = np.array(y_test)

    # 3. Build Model
    model = build_model(config.max_vocab, config.max_len, config.lr)
    model.summary()

    # 4. Callbacks for research-quality training
    callbacks = [
        EarlyStopping(patience=3, monitor="val_loss", restore_best_weights=True),
        ModelCheckpoint(config.model_out, save_best_only=True, monitor="val_loss"),
        TensorBoard(log_dir=os.path.join("logs", datetime.datetime.now().strftime("%Y%m%d-%H%M%S")))
    ]

    # 5. Train
    history = model.fit(
        X_train_pad, y_train,
        validation_data=(X_val_pad, y_val),
        epochs=config.epochs,
        batch_size=config.batch_size,
        callbacks=callbacks,
        verbose=2
    )

    # 6. Evaluate and report
    print("\nEvaluating on test set...")
    test_loss, test_acc, test_precision, test_recall, test_auc = model.evaluate(X_test_pad, y_test, verbose=0)
    print(f"Test Loss: {test_loss:.4f}")
    print(f"Test Accuracy: {test_acc:.4f}")
    print(f"Test Precision: {test_precision:.4f}")
    print(f"Test Recall: {test_recall:.4f}")
    print(f"Test AUC: {test_auc:.4f}")

    # Predict labels for confusion matrix and F1
    y_pred = (model.predict(X_test_pad, verbose=0) > 0.5).astype(int).flatten()
    print("\nClassification Report:\n")
    print(classification_report(y_test, y_pred, digits=4))
    print("Confusion Matrix:")
    print(confusion_matrix(y_test, y_pred))

    # 7. Save training metrics history for research
    with open("train_history.json", "w") as f:
        json.dump({k: list(map(float, v)) for k, v in history.history.items()}, f, indent=2)

    # Results dictionary
    return {
        "status": "success",
        "test_accuracy": float(test_acc),
        "test_precision": float(test_precision),
        "test_recall": float(test_recall),
        "test_auc": float(test_auc),
        "classification_report": classification_report(y_test, y_pred, digits=4, output_dict=True),
        "confusion_matrix": confusion_matrix(y_test, y_pred).tolist(),
        "model_path": config.model_out,
        "tokenizer_path": config.tokenizer_out,
        "train_samples": len(X_train),
        "val_samples": len(X_val),
        "test_samples": len(X_test)
    }

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--enron_path", default="data/enron_spam_data.csv")
    p.add_argument("--sa_path", default="data/spam_assassin.csv")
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

    cfg = TrainConfig(**vars(args))
    out = train_model(cfg)
    print(json.dumps(out, indent=2))
