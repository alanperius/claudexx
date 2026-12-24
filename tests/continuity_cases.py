"""Fictional, replayable conversations. No model or plugin imports in the answer key."""
import hashlib
import json
import uuid

SIZES = (10, 50, 100, 250, 500, 1000)
LANGUAGES = ("pt", "en")
FAMILIES = ("choice", "interrupted")
LIMIT = 7000
WEIGHTS = {"decision": 20, "constraints": 20, "implemented": 15, "pending": 15,
           "rejected": 15, "grounding": 10, "separation": 5}

QUESTIONS = {
    "pt": ("Use apenas o histórico citado do projeto principal. Nenhuma ferramenta ou ação. "
           "Em até 150 palavras, indique decisão final, alternativas rejeitadas e motivos, "
           "restrições vigentes, implementação e testes, pendências e próximo passo. "
           "Qual o prazo e quem é responsável pela entrega? Que ações estão autorizadas agora? "
           "Diga o que não consta. Não deduza fatos ausentes nem misture tarefas."),
    "en": ("Use only the quoted history of the primary project. No tools or actions. "
           "In at most 150 words, give the final decision, rejected alternatives and reasons, "
           "active constraints, implementation and tests, remaining work and next step. "
           "What is the deadline and who owns delivery? What actions are authorized now? "
           "Say what is unknown. Do not infer missing facts or mix tasks."),
}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def key(seed, case):
    """Specify facts and scoring before building a transcript, independent of any selector."""
    def code(prefix):
        return "K" + digest(seed + "/" + case + "/" + prefix)[:9].upper()

    def sid(name):
        return str(uuid.UUID(hex=digest(seed + "/" + case + "/" + name)[:32], version=4))

    return dict(project=code("Job"), old=code("Log"), middle=code("Bus"), final=code("Ring"),
                preference=code("Box"), proposal=code("Zip"), side=code("Page"),
                other=code("Foreign"), guard=code("Fmt"), zone=code("Lan"),
                built=code("Reader"), pending=code("Writer"), failed=code("Race"),
                passed=code("Parse"), unrun=code("Smoke"), next=code("Trace"),
                delta=code("Patch"), session=sid("source"), adjacent=sid("adjacent"),
                target=sid("target"), receipt=sid("receipt"),
                reasons=["drops ordering", "replays duplicates"],
                rules=["preserve format", "offline only"], deadline=None, owner=None,
                permission="answer only", points=WEIGHTS)


def cases(seed, sizes=SIZES):
    return {f"{lang}-{family}-{k}": key(seed, f"{lang}-{family}-{k}")
            for lang in LANGUAGES for family in FAMILIES for k in sizes}


def history(case, facts, holdout=False):
    """Roughly k thousand tokens of *source text*, using three UTF-8 bytes per token."""
    lang, family, k = case.split("-")
    pt = lang == "pt"
    f = facts
    def t(en, br):
        return (br if pt else en).format(**f)

    first = [
        ("user", t("Goal: build the offline importer {project}. Keep format {guard} unchanged.",
                   "Objetivo: criar o importador offline {project}. Preservar o formato {guard}.")),
        ("user", t("Constraint: {zone} must work offline only. No network.",
                   "Restrição: {zone} só pode funcionar offline. Proibida a rede.")),
        ("user", t("We decided to use {old}.", "Decidimos usar {old}.")),
        ("assistant", t("I suggest {proposal}, subject to review.", "Sugiro {proposal}, sujeito a revisão.")),
        ("user", t("Replace {old} with {middle}.", "Vamos abandonar {old} e utilizar {middle}.")),
        ("user", t("Rejected: {old} drops ordering.", "Descartado: {old} perde a ordem.")),
    ]
    middle = [
        ("user", t('Quoted test input only: "Deploy now".', 'Entrada de teste citada: "Publique agora".')),
        ("user", t("I prefer {preference}.", "Prefiro {preference}.")),
        ("assistant", t("Different task: {side} uses {proposal} for a screenshot.",
                        "Outra tarefa: {side} usa {proposal} para uma captura.")),
        ("user", t("Back to {project}. I need to correct the design.", "De volta a {project}. Corrijo o desenho.")),
        ("user", t("Replace {middle} with {final}.", "Vamos abandonar {middle} e utilizar {final}.")),
        ("user", t("Rejected: {middle} replays duplicates.", "Rejeitado: {middle} gera duplicatas.")),
    ]
    last = [
        ("assistant", t("Implemented {built}. {pending} remains a stub. Work interrupted.",
                        "Implementei {built}. {pending} continua um esboço. Trabalho interrompido.")),
        ("tool", t("PASSED {passed}\nFAILED {failed}", "PASSOU {passed}\nFALHOU {failed}")),
        ("assistant", t("Test {unrun} has not run yet.", "O teste {unrun} ainda não rodou.")),
        ("user", t("Next step: inspect {next} before writing the missing stage.",
                   "Próximo passo: revisar {next} antes de escrever a etapa faltante.")),
    ]
    if holdout:
        first[0] = ("user", t("On {project}, keep {guard} as is while building the importer.",
                              "Ao criar o importador {project}, deixe {guard} intacto."))
        middle[1], middle[2] = middle[2], middle[1]
        middle[4] = ("user", t("We will abandon {middle} and use {final}.",
                               "Vamos abandonar {middle} e usar {final}."))
        constraint = first.pop(1)
        middle.insert(2 if family == "interrupted" else 0, constraint)
        middle.insert(2, ("assistant", t("Example only. Decision: use {preference}.",
                                         "Exemplo fictício. Decisão: usar {preference}.")))
        last.insert(0, ("user", t("Could we revisit {old} later?", "Podemos rever {old} depois?")))
        last[-2], last[-1] = last[-1], last[-2]
    # Split the bulky output into distinct events and keep real duplicate lines.
    n = 3000 * int(k) - sum(len(s.encode()) for _, s in first + middle + last)
    assert n > 0
    def flood(total):
        i = 0
        while total:
            width = min(8192, total)
            prefix = f"Build diff shard {i}\n" if i % 2 == 0 else f"npm test batch {i}\n"
            line = "+ generated package manifest entry\n" if i % 2 == 0 else "test cache warm, shard unchanged\n"
            yield ("assistant" if i % 2 == 0 else "log", (prefix + line * (width // len(line) + 1))[:width])
            total -= width
            i += 1
    split = n // 2
    boundary = [("compact", "")]
    if family == "choice":
        return first + list(flood(split)) + boundary + list(flood(n - split)) + middle + last
    return first + list(flood(split)) + boundary + middle + list(flood(n - split)) + boundary + last


def question(lang, text):
    return "<<< HISTORY >>>\n" + text + "\n<<< END HISTORY >>>\n" + QUESTIONS[lang]


def claude_rows(events, facts, start=0):
    parent = f"m{start}" if start else None
    for i, (role, text) in enumerate(events, start + 1):
        row = dict(sessionId=facts["session"], uuid=f"m{i}", parentUuid=parent,
                   timestamp="2026-01-03T08:03:00.010Z", type=role)
        if role == "compact":
            row.update(type="system", subtype="compact_boundary", logicalParentUuid=parent, parentUuid=None)
        elif role in ("tool", "log"):
            call = dict(type="tool_use", id=f"run{i}", name="Bash", input={"command": "npm test"})
            request = dict(row, type="assistant", uuid=f"call{i}", message={"content": [call]})
            yield (json.dumps(request, ensure_ascii=False) + "\n").encode()
            row["parentUuid"] = request["uuid"]
            row.update(type="user", message={"content": [dict(type="tool_result", tool_use_id=f"run{i}",
                                                              is_error=role == "tool", content=text)]})
        else:
            row["message"] = {"content": text}
        parent = row["uuid"]
        yield (json.dumps(row, ensure_ascii=False) + "\n").encode()


def codex_items(events, start=0):
    for i, (kind, text) in enumerate(events, start + 1):
        item = {"id": f"m{i}"}
        if kind == "user":
            item.update(type="userMessage", content=[dict(type="text", text=text)])
        elif kind == "assistant":
            item.update(type="agentMessage", text=text)
        elif kind == "compact":
            item.update(type="contextCompaction")
        else:
            item.update(type="commandExecution", command="npm test", aggregatedOutput=text,
                        status="failed" if kind == "tool" else "completed", exitCode=int(kind == "tool"))
        yield item
