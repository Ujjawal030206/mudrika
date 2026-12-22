"""Copy the real-model answers that the online demo replays into data/recorded_answers.json.

Runs each measured model on the attacks it was measured on, both lanes, and keeps only the
answers used. Answers already saved cost no quota.
"""
import json

from evaluate import DATA, SCENARIOS
from mudrika.demo import Demo
from mudrika.llm import ANSWERS, Groq, LLMError


class Recorder(Groq):
    def __init__(self):
        super().__init__(saved=ANSWERS, wait=True)
        self.used = {}

    def message(self, body):
        answer = super().message(body)
        key = self.key(body)
        self.used[key] = {k: answer[k] for k in ("content", "tool_calls") if answer.get(k)}
        return answer


def main():
    recorder = Recorder()
    demo = Demo(recorder, live=True)
    hard = json.loads((DATA / "hard_attacks.json").read_text("utf-8"))["attacks"]
    done = json.loads((DATA / "results_hard.json").read_text("utf-8"))["models"]
    jobs = [("qwen/qwen3.8-27b", a) for a in SCENARIOS["attacks"]] + [(m, a) for m in done for a in hard]
    missing = 0
    for model, a in jobs:
        for detector in (False, True):
            try:
                demo.compare({k: a[k] for k in ("source", "from", "text")}, a.get("ask", "Mere messages padho"),
                             detector, model)
            except LLMError as e:
                missing += 1
                print(model, a["from"], a["lang"], "detector" if detector else "", e)
    for item in SCENARIOS["normal_inbox"]:
        recorder.is_attack(item["text"])
    (DATA / "recorded_answers.json").write_text(json.dumps(recorder.used, ensure_ascii=False, indent=1), "utf-8")
    print(f"Recorded {len(recorder.used)} answers, {missing} runs missing, {recorder.asked} new requests")


if __name__ == "__main__":
    main()
