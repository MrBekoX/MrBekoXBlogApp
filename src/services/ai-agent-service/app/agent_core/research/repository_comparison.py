"""Build a narrow architecture comparison from literal prose and checked C# examples."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..content.anchors import fold_text
from .planning import is_article_comparison_question

_DOC_PATH = "/dotnet/architecture/modern-web-apps-azure/common-web-application-architectures"
_NAME = r"[A-Za-z_][A-Za-z0-9_]{0,79}"
_FENCE = re.compile(r"(?ms)^[ \t]{0,3}(`{3,}|~{3,})[^\r\n]*\r?\n(.*?)^[ \t]{0,3}\1[ \t]*\r?$")
_FILE = re.compile(r"(?m)^\s*//\s*(?P<path>[A-Za-z0-9_./\\-]{1,220}\.cs)\s*$")
_REFERENCE = re.compile(r"(?m)^\s*dotnet add\s+([\w./\\-]+)\s+reference\s+([\w./\\-]+)")
_INTERFACE = re.compile(rf"\binterface\s+({_NAME})\b")
_CLASS = re.compile(rf"\bclass\s+({_NAME})(?:\([^\r\n)]*\))?\s*:\s*({_NAME})\b")
_CONTEXT = re.compile(rf"\bAddDbContext\s*<\s*({_NAME})\s*>")
_REGISTRATION = re.compile(rf"\b(AddScoped|AddTransient|AddSingleton)\s*<\s*({_NAME})\s*,\s*({_NAME})\s*>")
_EXTENSION = re.compile(rf"\bstatic\s+IServiceCollection\s+({_NAME})\s*\(\s*this\s+IServiceCollection\b")
_INNER = {"application": "Application", "domain": "Domain"}
_OUTER = {"persistence": "Persistence", "infrastructure": "Infrastructure"}
_INWARD = re.compile(r"\b(?:dis katman\w* ice bagimli\w*|outer layers depend inward|dependencies (?:point|flow) inward)\b")
_OUTWARD = re.compile(r"\b(?:ic katman\w* disa bagimli\w*|inner layers depend on (?:the )?outer layers|dependencies (?:point|flow) outward)\b")
_INTERFACE_PLACEMENT = re.compile(
    r"\brepository interface(?:s|'ler[i]?)?\s+(?:(?:are|is) (?:defined|declared|placed) in (?:the )?)?"
    r"(application|domain)\b(?:\s+layer|\s+katman\w*\s+(?:tanimlan\w*|yasar\w*|bulun\w*))"
)
_IMPLEMENTATION_PLACEMENT = re.compile(
    rf"\b(?:implementasyonlar?\s*\(\s*\w+\s*\)\s+({_NAME})\s+katman\w*\s+(?:yasar\w*|bulun\w*)"
    r"|repository implementations?\s+(?:are |is )?(?:defined in|located in|reside(?:s)? in|belong(?:s)? in) "
    r"(?:the )?(persistence|infrastructure)\b)"
)
_TABLE_CONFLICT = re.compile(r"\bapplication\s*(?:→|->)\s*(persistence|infrastructure)\b")
_QUESTION_CLAUSE = re.compile(r"[.!?;](?=\s|$)|\s+(?:(?:and|ve)\s+)?(?:also|ayrica)\b\s+"
                              r"|\s+(?:and|ve)\s+(?=(?:explain|show|describe|provide|listele|acikla|goster)\b)")
_DIRECTION_REQUEST = re.compile(r"\b(?:bagimlilik yon\w*|dependency direction|direction of (?:the )?dependenc\w*)\b")
_PLACEMENT_REQUEST = re.compile(r"\b(?:layer\w*|where|katman\w*|nerede)\b")
_WIRING_REQUEST = re.compile(r"\b(?:calisma zaman\w*|run time|runtime|dependency injection|bagimlilik enjeksiyon\w*)\b")
_COMPARISON_REQUEST = re.compile(r"\bmicrosoft\b.*\b(?:rehber\w*|guidance|guide|documentation)\b")
_OTHER_REQUEST = re.compile(r"\b(?:benchmark\w*|migration\w*|test kod\w*|test cases?|code example\w*|ornek kod\w*|"
                            r"performance|performans\w*|validation rules?|dogrulama kurall\w*|service lifetime\w*)\b")


@dataclass(frozen=True)
class DocumentedRepositoryComparison:
    answer: str
    article_quotes: tuple[str, ...]
    web_quotes: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class _RepositoryBinding:
    contract: str
    implementation: str
    interface_layer: str
    implementation_layer: str
    lifetime: str
    extension: str
    quotes: tuple[str, ...]


def _plain(value: str) -> str:
    return " ".join(fold_text(value).replace("’", "'").replace("**", "").replace("`", "").split())


def _supported_question(question: str) -> bool:
    text = _plain(question)
    if not (is_article_comparison_question(question) and re.search(r"\b(?:onion|clean) architecture\b", text)
            and re.search(r"\b(?:ef core|entity framework core)\b", text) and "microsoft" in text
            and re.search(r"\brepositor(?:y|ies)\b", text)
            and re.search(r"\b(?:arayuz\w*|interface\w*)\b", text)
            and re.search(r"\b(?:uygulamas\w*|implementasyon\w*|implementation\w*)\b", text)
            and re.search(r"\b(?:runtime|run time|calisma zaman\w*|dependency injection|bagimlilik enjeksiyon\w*)\b", text)
            and re.search(r"\b(?:bagimlilik|dependenc\w*)\b", text)):
        return False
    # Merely mentioning Domain or Microsoft does not turn an extra request
    # into one of the three comparisons this fallback can actually prove.
    for clause in _QUESTION_CLAUSE.split(text):
        if not clause.strip():
            continue
        repository_placement = "repositor" in clause and _PLACEMENT_REQUEST.search(clause)
        if _OTHER_REQUEST.search(clause) or not (
            _DIRECTION_REQUEST.search(clause) or repository_placement or _WIRING_REQUEST.search(clause)
            or _COMPARISON_REQUEST.search(clause)
        ):
            return False
    return True


def _layer(path: str) -> str | None:
    for part in reversed(re.split(r"[./\\]", path.casefold())):
        if part in _INNER or part in _OUTER:
            return (_INNER | _OUTER)[part]
    return None


def _line(body: str, match: re.Match[str]) -> str:
    start = body.rfind("\n", 0, match.start()) + 1
    end = body.find("\n", match.end())
    return body[start:len(body) if end < 0 else end].strip()


def _repository_binding(blocks: list[tuple[str, str]]) -> _RepositoryBinding | None:
    contracts = {}
    classes = {}
    ambiguous_contracts: set[str] = set()
    ambiguous_classes: set[tuple[str, str]] = set()
    startup = []
    for path, body in blocks:
        layer = _layer(path)
        if layer:
            for interface in _INTERFACE.finditer(body):
                previous = contracts.setdefault(interface[1], (layer, _line(body, interface)))
                if previous[0] != layer:
                    ambiguous_contracts.add(interface[1])
            for implementation in _CLASS.finditer(body):
                if implementation[2].endswith("Repository"):
                    pair = (implementation[2], implementation[1])
                    previous = classes.setdefault(pair, (layer, _line(body, implementation)))
                    if previous[0] != layer:
                        ambiguous_classes.add(pair)
        if path.endswith("/Program.cs") and "WebApplication.CreateBuilder(" in body:
            startup.append(body)

    matches: list[_RepositoryBinding] = []
    for path, body in blocks:
        layer = _layer(path)
        if layer not in _OUTER.values():
            continue
        extension = _EXTENSION.search(body)
        context = _CONTEXT.search(body)
        if not extension or not context:
            continue
        call_pattern = re.compile(rf"(?m)^\s*\.\s*{re.escape(extension[1])}\s*\(")
        startup_quotes = [_line(host, call) for host in startup if (call := call_pattern.search(host))]
        if not startup_quotes:
            continue
        for registration in _REGISTRATION.finditer(body):
            lifetime, contract, implementation = registration.groups()
            interface = contracts.get(contract)
            repository = classes.get((contract, implementation))
            if (not interface or not repository or interface[0] not in _INNER.values() or repository[0] != layer
                    or context[1] not in repository[1] or contract in ambiguous_contracts
                    or (contract, implementation) in ambiguous_classes):
                continue
            matches.append(_RepositoryBinding(contract, implementation, interface[0], layer, lifetime, extension[1], (
                interface[1], repository[1], _line(body, context), _line(body, registration), *startup_quotes[:1],
            )))
    return matches[0] if len(matches) == 1 else None


def _article_evidence(text: str, *, require_layer_chain: bool) -> tuple[_RepositoryBinding, tuple[str, ...], str | None] | None:
    fenced = list(_FENCE.finditer(text))
    bodies = [match[2] for match in fenced]
    blocks = [(match["path"].replace("\\", "/"), body) for body in bodies if (match := _FILE.search(body))]
    binding = _repository_binding(blocks)
    if not binding:
        return None
    prose = _FENCE.sub("", text)
    lines = [line.strip() for line in prose.splitlines() if 0 < len(line.strip()) <= 700]
    inward = [line for line in lines if not line.startswith("|") and _INWARD.search(_plain(line))]
    if not inward or any(_OUTWARD.search(_plain(line)) for line in lines if not line.startswith("|")):
        return None

    references = [(left, right, _line(body, match)) for body in bodies for match in _REFERENCE.finditer(body)
                  if (left := _layer(match[1])) and (right := _layer(match[2]))]
    if any(left in _INNER.values() and right in _OUTER.values() for left, right, _ in references):
        return None
    ref_quotes = [quote for left, right, quote in references
                  if left == binding.implementation_layer and right == binding.interface_layer]
    chain = {("Application", "Domain"), ("Infrastructure", "Application")} if require_layer_chain else set()
    chain_quotes = {(left, right): quote for left, right, quote in references if (left, right) in chain}
    if not chain <= chain_quotes.keys():
        return None
    interface = [(match[1].casefold(), line) for line in lines for match in _INTERFACE_PLACEMENT.finditer(_plain(line))]
    implementations = [((match[1] or match[2]).casefold(), line) for line in lines
                       for match in _IMPLEMENTATION_PLACEMENT.finditer(_plain(line))]
    if not ref_quotes or {layer for layer, _ in interface} != {binding.interface_layer.casefold()}:
        return None
    if {layer for layer, _ in implementations} != {binding.implementation_layer.casefold()}:
        return None
    table = next((line for line in lines if line.startswith("|") and _TABLE_CONFLICT.search(_plain(line))), None)
    quotes = (*binding.quotes, inward[0], ref_quotes[0], *chain_quotes.values(), interface[0][1], implementations[0][1])
    return binding, tuple(dict.fromkeys((*quotes, table) if table else quotes)), table


def _windows(text: str):
    for start_match in re.finditer(r"(?m)^[ \t]*\S", text):
        start = start_match.start()
        end = start
        for _ in range(3):
            newline = text.find("\n", end)
            end = len(text) if newline < 0 else newline + 1
            if end - start > 700:
                break
            yield text[start:end].strip()
            if end == len(text):
                break


def _microsoft_evidence(docs: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    for url, text in docs.items():
        try:
            parts = urlsplit(url)
            trusted = (parts.scheme == "https" and parts.netloc == "learn.microsoft.com"
                       and bool(re.fullmatch(r"/[a-z]{2}(?:-[a-z]{2})?" + re.escape(_DOC_PATH), parts.path.rstrip("/"))))
        except ValueError:
            trusted = False
        if not trusted or len(text) > 500_000:
            continue
        direction = placement = ef = runtime = ""
        for quote in _windows(text):
            value = _plain(quote)
            if not direction and re.search(r"dependenc\w* flow toward (?:the )?innermost|"
                    r"infrastructure and implementation details depend on the application core", value):
                direction = quote
            if (not placement and "application core" in value and "infrastructure" in value
                    and "interface" in value and "implement" in value
                    and re.search(r"(?:defin\w*|interfaces? (?:defined|are defined)|interfaces? in)\b", value)):
                placement = quote
            if (not ef and "ef core" in value and re.search(r"repositor(?:y|ies)", value)
                    and re.search(r"\b(?:infrastructure|implementation|dbcontext)\b", value)):
                ef = quote
            if (not runtime and "dependency injection" in value and "interface" in value
                    and re.search(r"\b(?:run time|runtime|composition root)\b", value)
                    and re.search(r"\b(?:program\.cs|startup|composition root)\b", value)
                    and re.search(r"\b(?:wir\w*|connect\w*)\b", value)):
                runtime = quote
        if direction and placement and ef and runtime:
            return tuple((url, quote) for quote in dict.fromkeys((direction, placement, ef, runtime)))
    return ()


def build_documented_repository_comparison(
    question: str, language: str, article_text: str, official_docs: Mapping[str, str],
) -> DocumentedRepositoryComparison | None:
    """Return only independently demonstrated article and Microsoft facts."""
    if not _supported_question(question) or len(article_text) > 500_000:
        return None
    require_layer_chain = all(re.search(rf"\b{layer}\b", _plain(question))
                              for layer in ("domain", "application", "infrastructure"))
    article = _article_evidence(article_text, require_layer_chain=require_layer_chain)
    web = _microsoft_evidence(official_docs)
    if not article or not web:
        return None
    binding, article_quotes, table = article
    interface = f"`{binding.contract}`"
    implementation = f"`{binding.implementation}`"
    registration = f"`{binding.lifetime}<{binding.contract}, {binding.implementation}>`"
    extension = f"`{binding.extension}`"
    arrows = [f"Application → {_OUTER[target]}" for target in dict.fromkeys(_TABLE_CONFLICT.findall(_plain(table or "")))]
    if language.casefold().startswith("tr"):
        chain = ("Domain iç katmandır ve altyapıya bağımlı değildir. Application, Domain’e bağımlıdır. "
                 "Infrastructure, Application’a bağımlıdır. ") if require_layer_chain else ""
        answer = (
            f"Makalenin metninde ve proje referansında bağımlılık dış katmandan içe doğrudur. "
            f"{chain}"
            f"{binding.implementation_layer}, {binding.interface_layer} katmanına bağımlıdır. "
            f"Repository arayüzü {interface} {binding.interface_layer} katmanında, EF Core uygulaması "
            f"{implementation} ise {binding.implementation_layer} katmanında bulunur.\n\n"
            f"Çalışma zamanında `Program.cs`, {extension} metodunu çağırır. Bu metot {registration} kaydıyla "
            "arayüzü uygulamaya bağlar ve bağımlılık enjeksiyonu bu kaydı kullanır.\n\n"
            "Microsoft’un Clean Architecture rehberinde de bağımlılıklar içe yönelir. Rehberde arayüzler "
            "Application Core’da, EF Core repository uygulamaları Infrastructure’dadır. Çalışma zamanında "
            "arayüz ve uygulama başlangıçtaki bağımlılık enjeksiyonu kaydıyla bağlanır."
        )
        if table:
            answer += (f"\n\nMakaledeki tabloda {' ve '.join(arrows)} yönü de "
                       "gösterilir. Bu, metindeki kuralla ve proje referansıyla uyuşmaz. Yukarıdaki derleme yönü "
                       "metne ve proje referansına dayanır.")
    else:
        chain = ("Domain is the inner layer and does not depend on Infrastructure. Application depends on Domain, "
                 "and Infrastructure depends on Application. ") if require_layer_chain else ""
        answer = (
            f"The article’s prose and project reference point inward: {binding.implementation_layer} depends on "
            f"{binding.interface_layer}. {chain}The repository interface {interface} lives in {binding.interface_layer}; "
            f"the EF Core implementation {implementation} lives in {binding.implementation_layer}.\n\n"
            f"At runtime, `Program.cs` calls {extension}, which binds the interface to its implementation "
            f"through the DI registration {registration}.\n\n"
            "Microsoft’s Clean Architecture guidance likewise sends dependencies inward. Its interfaces live in the "
            "Application Core, EF Core repository implementations live in Infrastructure, and dependency injection "
            "at startup connects implementations to interfaces at runtime."
        )
        if table:
            answer += (f"\n\nThe article’s table also shows {' and '.join(arrows)}. "
                       "That conflicts with the prose and project reference, which support the direction given here.")
    return DocumentedRepositoryComparison(answer, article_quotes, web)
