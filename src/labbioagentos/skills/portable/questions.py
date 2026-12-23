"""Separate writing questions from consulting history. No task identifiers or decision list."""


def question_input(interface, request):
    return dict(interface=interface, request=request)


def questions(response, randomizer):
    if not isinstance(response, dict) or set(response) != {"decisions"}:
        return None
    if not isinstance(response["decisions"], list):
        return None
    out = []
    for x in response["decisions"]:
        if not isinstance(x, dict) or set(x) != {"source", "question"}:
            return None
        q = x["question"]
        if not isinstance(q, str) or not q.strip() or x["source"] not in ("CURRENT", "PRIOR"):
            return None
        out.append(
            dict(
                id="q" + format(randomizer.getrandbits(28), "07x"),
                question=q.strip(),
                source=x["source"],
            )
        )
    if len(set(z["id"] for z in out)) != len(out):
        return None
    randomizer.shuffle(out)
    return out


def retrieve_input(interface, source, question):
    return dict(
        interface=interface,
        previous_program=[
            dict(line=i, code=t) for i, t in enumerate(source.splitlines(), 1) if t.strip()
        ],
        question=question,
    )


def attach(q, answer, source):
    if not isinstance(answer, dict) or set(answer) != {"value", "lines"}:
        return None
    idx = answer["lines"]
    if type(idx) is not list or not all(type(i) is int for i in idx):
        return None
    v = answer["value"]
    if not isinstance(v, str) or not v.strip():
        return None
    lines = source.splitlines()
    quoted = bool(idx) and all(0 < i <= len(lines) and lines[i - 1].strip() for i in idx)
    return dict(
        id=q["id"],
        question=q["question"],
        value=v.strip(),
        lines=idx,
        evidence=[lines[i - 1] for i in idx] if quoted else [],
        quoted=quoted,
    )


def release(index, answers):
    if index is None or any(answers.get(q["id"]) is None for q in index):
        return None
    return [dict(question=q["question"], value=answers[q["id"]]["value"]) for q in index]


def choose(index):
    if index is None:
        return None
    return [q for q in index if q["source"] == "PRIOR"]


def consultation(response):
    if type(response) is not dict or set(response) != {"decision"}:
        return None
    return (
        {"CONSULT": True, "PROCEED": False}.get(response.get("decision"))
        if type(response["decision"]) is str
        else None
    )


def implementation_input(interface, request, history):
    if history is None:
        return None
    return dict(interface=interface, request=request, history=history)


def with_lines(kept, notes):
    view = release(kept, notes)
    if view is None:
        return None
    for row, q in zip(view, kept, strict=True):
        note = notes[q["id"]]
        if note["quoted"]:
            row["cited_lines"] = list(note["evidence"])
    return view
