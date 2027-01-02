"""Tell a request about a command from the command itself. Content is kept as written."""
import re


_NAME = (
    r"(?:(?:구매|예약|교환|환불)\s*초안|가격\s*기록|상품\s*(?:비교|등록|순위)|쇼핑\s*검색|"
    r"AI\s*협업|근거\s*분석|동향\s*(?:검색|분석)|지식\s*검색|전화\s*준비|통화\s*메모|"
    r"일정\s*등록|예약\s*후보|(?:배송|보증|소모품|구독|공부)\s*관리|초안\s*검토|"
    r"파일\s*(?:백업|복원)|기록\s+(?:개인|세계|역사|기술|인과|전략|예측|자체|성공|실패|공부|프로젝트|오류|해결))"
)
_COMMAND = re.compile(_NAME + r"(?:을|를|이|가|은|는)?\s*(.+)", re.I)
_FILLER = r"(?:좀|한번|하나|나한테|지금|다시|빨리|자세히|새로)"
_EMPTY = re.compile(
    _FILLER + r"+|" + _FILLER + r"*"
    r"(?:(?:어떻게|뭐|무슨|어디서|왜)(?:사용|하는거|하는건|뜻|하는기능)?(?:해|해요|야|예요|나요|하지|되나요|인가요)|"
    r"(?:작성|저장|작성해|만들어|적어|남겨|조회|정리|등록|열어|알려|보여|찾아|설명|써|해|확인|추천|도와)"
    r"(?:해)?(?:봐|줘|줘요|주세요|줄래|줄래요|줄수있어|줄수있어요|줄수있니|줄수있나|줄수있나요|줄수있을까|"
    r"줄수있을까요|주실래요|부탁해|부탁해요|줘봐)?|"
    r"(?:사용법|방법|예시|기능|하는법|형식)(?:이|은|는|도)?(?:좀)?(?:(?:알려|보여)줘|있어|있어요|있니|있나요|뭐야|어때)?|"
    r"부탁해|뭐야|뭔데|가능해)"
)
# Commands that keep whatever follows them. A sentence addressed to the assistant must not become a saved item.
_KEEP = re.compile(
    r"((?:구매|예약|교환|환불)\s*초안|기록\s+(?:개인|세계|역사|기술|인과|전략|예측|자체|성공|실패|공부|프로젝트|오류|해결))"
    r"(?:을|를|이|가|은|는|도|만)?\s*(.+)"
)
_WRITE = r"(?:써|작성해|만들어|적어|남겨|저장해|등록해|도와)"
# ‘써 줘 키보드로’: the request comes first and a remark follows.
_ASKED_FIRST = re.compile(_FILLER + r"*\s*" + _WRITE + r"\s*(?:줘요?|주세요|줄래요?|주실래요|줘\s*봐)(?=\s)")
# ‘내일 쓸까’, ‘이렇게 쓰면 돼’: wondering about writing it, not the text to keep.
_WONDERING = re.compile(
    r"(?:(?:쓸|작성할|만들|적을|남길|저장할|등록할)(?:까요?|수있(?:어요?|나요?|니|을까요?)|래요?)|"
    r"(?:써|작성해|만들어|적어|남겨|저장해|등록해)(?:야(?:해요?|하나요?|돼요?|되나요?|할까요?)|도(?:돼요?|될까요?|되나요?))|"
    r"(?:쓰|작성하|만드|적|남기|저장하|등록하)(?:면(?:돼요?|되나요?|될까요?)|는(?:거야|건가요?|거지|거예요)))$"
)
_ASKING = re.compile(_FILLER + r"*\s*(?:어떻게|뭐|뭘|뭔|무슨|무엇|어디|왜|언제(?!나)|누가|어떤|얼마)(?!든)")
_ASKING_END = re.compile(r"(?:야|나요?|니|냐|까요?|어요?|아요?|해요?|돼요?|봐요?|죠|건가요?|인가요?|래요?|데요?)$")
# ‘기록 실패 했어 오늘도’: the command word is being used as an ordinary noun.
_ABOUT_IT = re.compile(
    r"(?:(?:안|못)\s*)?(?:했(?:어요?|네요?|다|는데|음|지|잖아|습니다)|해서|해야(?:지|돼|해|하나|함)?|하면\s*(?:돼|되|어떡|어때|안)\S*|"
    r"하고\s*싶\S*|하려(?:고|면)|할(?:래|게|까)요?|할\s*(?:수|줄)(?=\s)\S*|하는\s*(?:법|방법|거|건)|합니다|해요|"
    r"됐(?:어요?|다|네요?|습니다)|돼요?|되(?:나요?|는데|네요?)|됩니다)(?=\s|$)"
)
_QUOTES = {'"': '"', "'": "'", "“": "”", "‘": "’", "「": "」"}
_STATED = re.compile("(" + _NAME + r")(?:\s*[:：]\s*(.+)|\s+(.+))", re.I)


def no_argument(text):
    match = _COMMAND.fullmatch(text)
    if not match:
        return False
    tail = re.sub(r"\s+", "", match[1]).rstrip(".?!~…。？！")
    return not tail or bool(_EMPTY.fullmatch(tail))


def private_prefix(text):
    """Keep incomplete phone numbers, free-form notes and payment details local."""
    return re.match(r"^(?:전화\s*준비|통화\s*메모|(?:구매|예약|환불|교환)\s*초안)", text)


def stated(text):
    """‘기록 프로젝트: 정리’ or ‘지식 검색 "방법"’ gives the content as written. Returns the plain command."""
    match = _STATED.fullmatch(text)
    if not match:
        return None
    content = (match[2] or "").strip()
    if match[2] is None:
        quoted = match[3].strip()
        if len(quoted) < 3 or _QUOTES.get(quoted[0]) != quoted[-1] or quoted[-1] in quoted[1:-1]:
            return None
        content = quoted[1:-1].strip()
    return " ".join(match[1].split()) + " " + content if content else None


def about_saving(text):
    """A short question or remark about a draft or a record, as opposed to the text to keep."""
    match = _KEEP.fullmatch(text)
    if not match:
        return False
    tail = match[2].strip()
    core = tail.rstrip(".?!~…。？！ ")
    squeezed = re.sub(r"\s+", "", core)
    if not squeezed or len(squeezed) > 24:
        return False
    if _ASKED_FIRST.match(core) or _ABOUT_IT.match(core) or _WONDERING.search(squeezed):
        return True
    return bool(_ASKING.match(core)) and (tail.endswith(("?", "？")) or bool(_ASKING_END.search(squeezed)))
