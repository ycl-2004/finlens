"""Explicit issuer attribution shared by peer report verification and scoring."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from typing import NamedTuple

_CITATION = re.compile(r"\[[^\]\n]+:(?:10-K|10-Q|8-K):[^\]\n]+\]")
# "vs." does not end a sentence
_SENTENCE = re.compile(r"(?<=[.!?;])(?<!\bvs\.)\s+", re.IGNORECASE)
# The row under a Markdown table header: "| :--- | ---: |"
_DELIMITER_ROW = re.compile(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
# Words that set one side against another: "71.07% versus 49.52%"
_CONTRAST = r"versus|vs\.?|against|compare[ds]? (?:\w+ly )?(?:with|to)|relative to|than"
# Verbs that set their subject over the company named after them: "CRM leads MSFT on margin"
_OVERTAKE = (
    r"leads|trails|lags|tops|edges|beats"
    r"|exceed(?:s|ed|ing)?|outperform(?:s|ed|ing)?|outpac(?:es|ed|ing)|surpass(?:es|ed|ing)?"
)
# Where a sentence that compares companies can pass from one to the other. A comma inside a
# number ("$13,377M") and a hyphen inside a word are not breaks.
_CLAUSE_BREAK = (
    rf",(?!\d)|[;()]|:(?=\s)|\s[\u2014\u2013-]\s"
    rf"|\b(?:{_CONTRAST}|{_OVERTAKE}|while|whereas|and|but)\b"
)
# "25.33 points below NVDA's", "a 15.16 pp lead over JNJ" set a company against the one named
# right after the word. "86.87% below spot" and "10.82% below for AMZN" do not.
_BESIDE = {"above", "below", "over"}
_CONTRAST_RE = re.compile(_CONTRAST, re.IGNORECASE)
# A yardstick that is no company: "AMD's volatility versus SPY was 71.07%" is still about AMD
_YARDSTICK_RE = re.compile(
    r"\s*(?:(?:the|its|a)\s+)?(?:(?:broader|overall|wider)\s+)?(?:SPY|S&P|market|index|benchmark)\b"
    r"(?![-\s]+(?:lead|peer))",  # "the market leader's 74.92%" is a company's
    re.IGNORECASE,
)
_OVERTAKE_RE = re.compile(_OVERTAKE, re.IGNORECASE)
# Words that start the other half of a sentence: "Its margin was 30%, while MSFT earned 40%"
_TURNS = {"while", "whereas", "but"}
_RESPECTIVELY = re.compile(r"\brespectively\b", re.IGNORECASE)
# A company written by name just before its ticker in brackets: "Visa (V)"
_NAME_BEFORE = re.compile(r"[A-Z][\w&.'-]*\s*$")
# A figure that ends right before a bracket: "22.63% (V)", "2.12% (CVaR 3.14%) for MA"
_FIGURE_BEFORE = re.compile(
    r"(?<![\w.,])[-\u2013\u2212+]?\$?\d[\d.,]*"
    r"(?:\s?(?:%|x|\u00d7|[KMBT]n?|percent|percentage points|points|pp"
    r"|thousand|million|billion|trillion))?[\s*]*$",
    re.IGNORECASE,
)


class Passage(NamedTuple):
    """Part of a report whose figures are stated about one company.

    `context` is the sentence, or the table cell after its column and row labels: the words
    that say what a figure is, such as "drawdown" or "VaR". Only `context[start:end]` belongs
    to `owner`. Without an owner the figures are stated about no company in particular.

    `alternative` is set after a contrast that names no company ("28.40% vs 22.97%"). The
    second figure is then read as the other company's, but a sentence may just as well set two
    figures of its subject side by side ("$169.39 versus a spot price of $332.67"): that
    subject is the alternative.
    """

    owner: str | None
    context: str
    start: int
    end: int
    alternative: str | None = None

    @property
    def text(self) -> str:
        return self.context[self.start : self.end]


def issuer_passages(text: str, tickers: Sequence[str]) -> Iterator[Passage]:
    """Split a comparison by the company each clause or table cell is about.

    A sentence is read clause by clause. A clause is about the one company it names, wherever
    in the clause the name stands ("31.05% for AVGO"). A clause that names none continues the
    company before it, and so does a sentence that names none ("Its drawdown was 12.71%").
    After a contrast ("versus", "than", "leads") the clause is about the other side: the
    company it names, or in a comparison of two the other one. The sentence then returns to
    its subject. A citation is evidence, never a change of subject.
    """
    if len(tickers) < 2:
        yield Passage(tickers[0] if tickers else None, text, 0, len(text))
        return
    symbols = {alias: tk for tk in tickers for alias in (tk, tk.replace("-", "."))}
    # Latin letters only: Chinese is written without spaces around a ticker
    ticker = r"(?<![A-Za-z0-9_.-])(?:" + "|".join(map(re.escape, symbols)) + r")(?![A-Za-z0-9_-])"
    pattern = re.compile(ticker)
    clause_break = re.compile(
        rf"(?i:{_CLAUSE_BREAK})|\b(?i:{'|'.join(sorted(_BESIDE))})(?=\s+{ticker})"
    )

    def named(fragment: str) -> list[str]:
        return list(dict.fromkeys(symbols[m.group()] for m in pattern.finditer(fragment)))

    def unique(fragment: str) -> str | None:
        names = named(fragment)
        return names[0] if len(names) == 1 else None

    def other(owner: str | None) -> str | None:
        rest = [tk for tk in tickers if tk != owner]
        return rest[0] if owner and len(rest) == 1 else None

    # The company after a bracket that stands between it and its figure: ") for MA"
    after_bracket = re.compile(rf"\s*(?:for|at)\s+(?P<ticker>{ticker})")

    def give_figure(passages: list[Passage], index: int, company: str) -> bool:
        """Give `company` the figure that ends `passages[index]`, unless its words name one."""
        passage = passages[index]
        figure = _FIGURE_BEFORE.search(passage.text)
        if not figure or named(passage.text):
            return False
        split = passage.start + figure.start()
        passages[index : index + 1] = [
            passage._replace(end=split),
            Passage(company, passage.context, split, passage.end),
        ]
        return True

    def walk(
        sentence: str, inherited: str | None, subject: str | None
    ) -> tuple[list[Passage], str | None, str | None]:
        """Read a sentence that opens on `subject`.

        Returns its passages, the company it ends on, and the company its own words say it
        opens on. `inherited` is the company the text before it ended on.
        """
        passages: list[Passage] = []
        # During a contrast the clauses are about `aside`. `implied` says no company was named
        # for it: it is then the other of two, or unknown among more. Once a named contrast
        # is over, what follows may still belong to it ("$96.68B FCF vs. AVGO's $63.89B
        # revenue, $26.91B FCF"): `lingering` offers it as the alternative.
        aside: str | None = None
        implied = contrasted = lingering = False
        outside: list[tuple[str | None, str | None, bool, bool, bool]] = []  # around brackets
        brackets: list[int] = []  # the first passage inside each open bracket
        opening: str | None = None
        opened = False
        first_aside: str | None = None
        start, breaker, before = 0, "", ""
        beaten: str | None = None  # the company a clause ended on after "leads" or "exceeds"

        def opens_on(company: str, word: str) -> None:
            """Note the first company named as a subject: the sentence opens on it, unless it
            starts the second half ("..., while MSFT"), which leaves the first to the other."""
            nonlocal opening, opened
            if not opened:
                turned = other(company) or (inherited if inherited != company else None)
                opening, opened = (turned if word in _TURNS else company), True

        for match in [*clause_break.finditer(sentence), None]:
            end = match.start() if match else len(sentence)
            clause = sentence[start:end]
            names = named(clause)
            word = breaker.lower()
            overtaken = False
            if word == "(":
                outside.append((subject, aside, implied, contrasted, lingering))
                closes = match.group().strip() if match else ""
                ticker_first = clause.strip() in symbols
                # "22.63% (V)": the bracket says whose figure stands before it
                labels_figure = (
                    ticker_first
                    and closes == ")"
                    and give_figure(passages, len(passages) - 1, names[0])
                )
                brackets.append(len(passages))
                if (
                    ticker_first
                    and not labels_figure
                    and closes in {")", ","}
                    and _NAME_BEFORE.search(sentence, 0, start - 1)
                ):
                    # "Visa (V)" names the company written before the brackets: it is the
                    # subject from there on, or the other side of the contrast it stands in.
                    if contrasted:
                        outside[-1] = (subject, names[0], False, True, False)
                        first_aside = first_aside or names[0]
                    else:
                        outside[-1] = (names[0], aside, implied, False, False)
                        opens_on(names[0], before)
                    subject, names = names[0], []
                    beaten = None
                elif contrasted and not implied:
                    subject, beaten = aside, None  # "versus AVGO (43.43x)"
                contrasted = lingering = False
                if beaten:
                    # "MA (52.33%) leads V (48.05%)": the brackets are about V. They may also
                    # set both sides ("V leads MA (0.875 vs 0.555)"), so the subject stays open.
                    subject, aside, lingering = beaten, subject, True
            elif word == ")" and outside:
                # The words after the brackets go on where the words before them stopped
                subject, aside, implied, contrasted, lingering = outside.pop()
                first = brackets.pop()
                label = after_bracket.match(clause)
                if label and first:
                    # "2.12% (CVaR 3.14%) for MA": both figures are about MA
                    company = symbols[label.group("ticker")]
                    if not any(named(passage.text) for passage in passages[first:]):
                        passages[first:] = [
                            passage._replace(owner=company, alternative=None)
                            for passage in passages[first:]
                        ]
                    give_figure(passages, first - 1, company)
            elif (_CONTRAST_RE.fullmatch(breaker) or word in _BESIDE) and (
                names or not _YARDSTICK_RE.match(clause)
            ):
                aside, implied, contrasted, lingering = other(subject), True, True, False
            elif _OVERTAKE_RE.fullmatch(breaker) and len(names) == 1:
                # "CRM leads MSFT on margin": the clause is about MSFT, the sentence about CRM
                overtaken, contrasted, lingering = True, False, False
            elif not (word == "and" and contrasted and not names):
                # "and" carries a contrast on ("against MA's 2.12% and 3.14%") unless it
                # brings in a company of its own ("... and AMD's $53.63 against ...")
                lingering = word not in _TURNS and (lingering or (contrasted and not implied))
                contrasted = False

            beaten = None
            if overtaken:
                first_aside = first_aside or names[0]
                passages.append(Passage(names[0], sentence, start, end))
                # What follows may go on about it: "exceed the JNJ figures of 2.12% and 2.16%"
                aside, implied, lingering = names[0], False, True
                if clause[list(pattern.finditer(clause))[-1].end() :].strip() in {
                    "",
                    "'s",
                    "\u2019s",
                }:
                    beaten = names[0]
            elif len(names) > 1:
                # Several companies and nothing to part them: each figure follows a name
                mentions = list(pattern.finditer(clause))
                owner = aside if contrasted else subject
                passages.append(Passage(owner, sentence, start, start + mentions[0].start()))
                for index, mention in enumerate(mentions):
                    stop = mentions[index + 1].start() if index + 1 < len(mentions) else len(clause)
                    owner = symbols[mention.group()]
                    passages.append(Passage(owner, sentence, start + mention.start(), start + stop))
                if contrasted:
                    aside, implied = owner, False
                    first_aside = first_aside or names[0]
                else:
                    subject, lingering = owner, False
                    opens_on(names[0], word)
            elif contrasted:
                if names:
                    aside, implied = names[0], False
                    first_aside = first_aside or aside
                # After "and" a contrast may go on ("against MA's 2.12% and 3.14%") or be over
                # ("versus 35.70x for AAPL and 47.47x P/FCF")
                either = implied or word == "and"
                passages.append(Passage(aside, sentence, start, end, subject if either else None))
            elif names:
                # The company the words before the name were about: the sentence's so far, or
                # for a sentence that opens on this name, the one the text before it ended on
                previous = subject if subject != names[0] else inherited
                subject, lingering = names[0], False
                opens_on(subject, word)
                name = next(pattern.finditer(clause))
                split = start + name.start()
                if (
                    previous not in (None, subject)
                    and re.search(r"\d", clause[: name.start()])
                    and re.search(r"\d", clause[name.end() :])
                ):
                    # "17.18% drawdown compares well with MA's 18.48%": the figure before the
                    # name may still be about the company the sentence was on
                    passages.append(Passage(subject, sentence, start, split, previous))
                    passages.append(Passage(subject, sentence, split, end))
                else:
                    passages.append(Passage(subject, sentence, start, end))
            else:
                passages.append(
                    Passage(subject, sentence, start, end, aside if lingering else None)
                )
            if match is None:
                break
            before, breaker = word, match.group().strip()
            start = match.end()
        if not opened:
            # Named only as the other side ("71.07% versus 67.77% for AVGO"), or not at all
            opening = other(first_aside) or inherited

        # "... of 14.50% and 13.13%, respectively" may list one figure per company, in the
        # order the sentence names them, or two figures of the company it is on
        listing = _RESPECTIVELY.search(sentence)
        order = named(sentence)
        if listing and len(order) > 1:
            listed = [
                index
                for index, passage in enumerate(passages)
                if passage.start < listing.end() and re.search(r"\d", passage.text)
            ][-len(order) :]
            if len(listed) == len(order) and not any(named(passages[i].text) for i in listed):
                for index, company in zip(listed, order, strict=True):
                    passage = passages[index]
                    if passage.alternative is None and company != passage.owner:
                        passages[index] = passage._replace(alternative=company)
        return passages, (outside[0][0] if outside else subject), opening

    heading = None
    columns: list[str | None] = []
    header: list[str] = []
    lines = _CITATION.sub("", text).splitlines()
    for number, line in enumerate(lines):
        if "|" in line:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            labels = [unique(cell) for cell in cells]
            is_header = bool(
                _DELIMITER_ROW.match(lines[number + 1] if number + 1 < len(lines) else "")
            )
            if is_header:
                # The row above a delimiter row is the header, whatever else its labels carry
                # ("NVDA (FY2026)"). Its own cells are still read below, under those labels.
                columns, header = labels, cells
            elif sum(label is not None for label in labels) >= 2 and not re.search(r"\d", line):
                # A table written without a delimiter row: only a row free of digits can be
                # taken for a header, or a row of figures would escape the check.
                columns, header = labels, cells
                continue
            row = unique(line) or heading
            for index, cell in enumerate(cells):
                column = columns[index] if index < len(columns) else None
                labelled = [] if is_header else [header[index] if index < len(header) else ""]
                if index:
                    labelled.append(cells[0])
                lead = " ".join(part for part in labelled if part)
                context = f"{lead} {cell}" if lead else cell
                yield Passage(
                    labels[index] or column or row, context, len(context) - len(cell), len(context)
                )
            continue
        columns, header = [], []
        if line.lstrip().startswith("#"):
            heading = unique(line)
        subject = heading
        for sentence in _SENTENCE.split(line):
            # Once to learn which company the sentence opens on, once to read it from there
            opening = walk(sentence, subject, None)[2]
            passages, subject, _ = walk(sentence, subject, opening)
            yield from passages
