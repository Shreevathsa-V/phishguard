# backend/app/ml_utils.py
import os, requests
from pathlib import Path
import json
from typing import Union, Sequence
import numpy as np
from tensorflow.keras.preprocessing.sequence import pad_sequences
from tensorflow.keras.preprocessing.text import tokenizer_from_json
from tensorflow.keras.models import load_model as keras_load_model
from app.preprocess import clean_text

MODEL_PATH = Path("saved/model.keras")
TOKENIZER_PATH = Path("saved/tokenizer.json")

def ensure_model_files():
    MODEL_URL = os.getenv("MODEL_URL")
    TOKENIZER_URL = os.getenv("TOKENIZER_URL")
    MODEL_PATH.parent.mkdir(exist_ok=True)
    if not MODEL_PATH.exists() and MODEL_URL:
        print("📥 Downloading model from Google Drive...")
        r = requests.get(MODEL_URL)
        with open(MODEL_PATH, "wb") as f:
            f.write(r.content)
    if not TOKENIZER_PATH.exists() and TOKENIZER_URL:
        print("📥 Downloading tokenizer...")
        r = requests.get(TOKENIZER_URL)
        with open(TOKENIZER_PATH, "wb") as f:
            f.write(r.content)
            
def load_model(path: str):
    return keras_load_model(path)

def load_tokenizer(path: str):
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read().strip()

    # Try JSON parse
    try:
        obj = json.loads(raw)
        # if obj is dict, convert to JSON string (tokenizer_from_json expects str)
        if isinstance(obj, dict):
            raw_json_str = json.dumps(obj)
            return tokenizer_from_json(raw_json_str)
        # if already a string, pass through
        return tokenizer_from_json(obj)
    except Exception:
        # fallback: pass raw content directly
        return tokenizer_from_json(raw)

def predict_texts(model, tokenizer, texts: Sequence[str], max_len: int = 200):
    # Clean texts
    cleaned = [clean_text(t) for t in texts]
    sequences = tokenizer.texts_to_sequences(cleaned)
    x = pad_sequences(sequences, maxlen=max_len, padding="post", truncating="post")
    preds = model.predict(np.array(x), verbose=0)
    preds = np.squeeze(preds)
    # Ensure array-like
    arr = np.atleast_1d(preds.astype(float))
    # If model yields logits, convert with sigmoid
    if np.any(arr < 0) or np.any(arr > 1):
        arr = 1.0 / (1.0 + np.exp(-arr))
    return [float(v) for v in arr]