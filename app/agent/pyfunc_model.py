"""MLflow pyfunc wrapper around the agent: this is what goes into the Model Registry.

The model stores only a small config (which agent version to run). The code itself is NOT
copied into the artifact: the wrapper imports `app.agent` from the repository at load time,
so loading works from a checkout at the commit recorded in the version's `git_commit` tag.
The provider key is never stored: the adapter is built from the environment inside predict().
"""

import dataclasses
import json
import tempfile
from pathlib import Path

import mlflow.pyfunc
import pandas as pd

from app.agent.db import reset_db
from app.agent.loop import run_agent
from app.agent.models import make_adapter
from app.config import get_settings


class ShopAgentModel(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        self.config = json.loads(Path(context.artifacts["config"]).read_text(encoding="utf-8"))

    def predict(self, context, model_input, params=None):
        """model_input: DataFrame with a `question` column (or a list of strings).

        Every question is a separate one-message dialog on a fresh database: the wrapper is for
        checking a registered version, the service (stage 4) calls run_agent itself.
        """
        questions = model_input["question"].tolist() if isinstance(model_input, pd.DataFrame) else list(model_input)
        settings = dataclasses.replace(get_settings(), agent_version=self.config["agent_version"])
        adapter = make_adapter(settings)  # MODEL_ADAPTER decides real/mock at predict time
        out = []
        for question in questions:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = str(Path(tmp) / "shop.db")
                reset_db(db_path)
                res = run_agent([{"role": "user", "content": question}], adapter, db_path, settings)
            out.append({"answer": res.answer, "status": res.status, "agent_version": self.config["agent_version"],
                        "prompt_version": res.prompt_version, "total_tokens": res.total_tokens})
        return out


def write_config(path: Path, agent_version: str, prompt_version: str) -> Path:
    path.write_text(json.dumps({"agent_version": agent_version, "prompt_version": prompt_version}), encoding="utf-8")
    return path
