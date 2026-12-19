"""SageMaker scikit-learn container entry point."""
import json
import os

import joblib


def model_fn(model_dir):
    return joblib.load(os.path.join(model_dir, "model.joblib"))


def input_fn(body, content_type):
    return json.loads(body)["instances"]


def predict_fn(rows, model):
    return model.predict_proba(rows)[:, 1].tolist()
