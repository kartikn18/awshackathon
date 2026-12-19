"""Deploy model.joblib to SageMaker serverless.  python deploy_endpoint.py <sagemaker-role-arn>"""
import sys
import tarfile
from pathlib import Path

import sklearn
from sagemaker import Session
from sagemaker.serverless import ServerlessInferenceConfig
from sagemaker.sklearn import SKLearnModel

# The container's scikit-learn must match the one that pickled the model.
CONTAINER = "1.4-2"

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if not sklearn.__version__.startswith("1.4"):
        sys.exit("Train with scikit-learn 1.4.x (Python 3.12 or older) to match the container.")
    root = Path(__file__).resolve().parent
    with tarfile.open(root / "model.tar.gz", "w:gz") as tar:
        tar.add(root / "model.joblib", "model.joblib")
    data = Session().upload_data(str(root / "model.tar.gz"), key_prefix="crashgrid")
    SKLearnModel(model_data=data, role=sys.argv[1], entry_point=str(root / "inference.py"),
                 framework_version=CONTAINER).deploy(
        endpoint_name="crashgrid-classifier",
        serverless_inference_config=ServerlessInferenceConfig(memory_size_in_mb=2048, max_concurrency=5))
