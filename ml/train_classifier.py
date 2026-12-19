"""Train the baseline classifier on SIMULATED data. Scores say nothing about real roads."""
import random
import sys
from pathlib import Path

import joblib
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "lambdas"))
from common.features import NAMES, vector  # noqa: E402


def sample(crash, rng):
    before = rng.uniform(30, 120)
    if crash:
        f = [rng.gauss(6, 1.5), before, rng.uniform(0, 15), rng.gauss(300, 120), rng.uniform(6, 60)]
    else:  # hard stops, potholes, drops: each shares some crash traits
        kind = rng.choice(["hard_stop", "pothole", "drop"])
        after = rng.uniform(0, 20) if kind == "hard_stop" else before + rng.gauss(0, 5)
        peak = rng.gauss(1.5, 0.5) if kind == "hard_stop" else rng.gauss(5, 1.2)
        gyro = rng.gauss(500 if kind == "drop" else 60, 60)
        f = [peak, before, after, gyro, rng.uniform(0, 20) if kind == "hard_stop" else 0]
    return vector(dict(zip(NAMES, [max(0, v) for v in f])))


if __name__ == "__main__":
    rng = random.Random(7)
    y = [i % 2 for i in range(4000)]
    X = [sample(label, rng) for label in y]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=7, stratify=y)
    model = GradientBoostingClassifier(random_state=7).fit(Xtr, ytr)
    print("SIMULATED DATA ONLY")
    print(classification_report(yte, model.predict(Xte), digits=3))
    joblib.dump(model, ROOT / "model.joblib")
