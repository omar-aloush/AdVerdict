"""Local semantic retrieval for the brief and a bounded one-variable experiment."""

from functools import lru_cache
import re
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from vision import HOME, calls


@lru_cache(1)
def engine():
    folder = HOME / "semantic"
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    return tokenizer, ort.InferenceSession(
        str(folder / "model_quantized.onnx"),
        options,
        providers=["CPUExecutionProvider"],
    )


@lru_cache(4096)
def encode(s):
    tok, m = engine()
    ids = np.array([tok.encode(s).ids], dtype=np.int64)
    calls["semantic"] += 1
    calls["semantic_tokens"] += ids.size
    x = m.run(
        None,
        {
            "input_ids": ids,
            "attention_mask": np.ones_like(ids),
            "token_type_ids": np.zeros_like(ids),
        },
    )[0][0].mean(axis=0)
    return x / np.linalg.norm(x)


def retrieve(query, choices):
    v = encode(query)
    return max(choices, key=lambda line: float(encode(line) @ v))


ANGLES = {
    "Check eligibility and offer conditions before submitting an application": "Lead with the eligibility check from the offer",
    "Fulfillment, delivery availability and service area": "Move the service-area check into the opening line",
    "First app session, installation or onboarding": "Make the first in-app action the opening instruction",
    "Product size, fit and compatibility before checkout": "Ask the buyer to check product fit in the first line",
    "Verify that a workflow was completed or published successfully": "Describe the completion check in the opening line",
    "Complete a first purchase or order": "Make the first order the opening action",
}


def prepare(case):
    r = case["request"]
    brief = case["brief"]
    passages = [
        line
        for line in brief.splitlines()
        if line
        and not line.startswith("#")
        and "Campaign ID" not in line
        and not re.search(r"budget|allowance|deadline", line, re.I)
    ]
    query = r["question"] + " " + r["success_event"].replace("_", " ")
    passage = retrieve(query, passages or [brief.splitlines()[0]])
    angle = retrieve(query + " " + passage, ANGLES)
    return dict(
        brief_evidence=passage,
        experiment=ANGLES[angle],
        event=r["success_event"],
        tools=[
            "brief",
            "performance",
            "media",
            "comparison",
            "allocation",
            "verification",
        ],
    )
