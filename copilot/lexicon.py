"""Multilingual lexicons.

They serve two purposes:
1. Deterministic safety guards (guards.py). These run in front of and behind any LLM and can only
   ADD risk flags, never remove them.
2. The offline mock LLM (llm.py), which stands in for a real model. A real model would replace the
   topic lexicon; the safety patterns stay because hard rules must not depend on a model's mood.

Supported in the mock: en, ru, es, ar. Anything else is reported as language "unknown" and routed
to a person.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- language detection
_ES_WORDS = {"el", "la", "los", "las", "de", "que", "mi", "cuenta", "cómo", "como", "puedo", "para", "por", "un", "una",
             "quiero", "hola", "dinero", "mis", "retirar", "depósito", "deposito", "no", "me", "con", "cuánto", "cuanto",
             "tiempo", "tarda", "su", "es", "en", "y", "ayuda", "tengo", "verificar", "abrir", "debería", "deberia"}
_EN_WORDS = {"the", "is", "my", "i", "to", "and", "how", "what", "do", "can", "a", "of", "in", "it", "for", "have",
             "not", "was", "are", "me", "you", "your", "account", "when", "why", "this", "with", "on", "be", "will"}
_OTHER_LATIN = {"le", "les", "je", "mon", "compte", "comment", "pour", "est", "vous", "und", "ich", "mein", "konto",
                "wie", "der", "die", "das", "não", "nao", "conta", "meu", "uma", "você", "voce", "che", "per", "il"}


def detect_language(text: str) -> tuple[str, float]:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return "unknown", 0.0
    cyr = sum("\u0400" <= ch <= "\u04ff" for ch in letters) / len(letters)
    arab = sum("\u0600" <= ch <= "\u06ff" for ch in letters) / len(letters)
    cjk = sum("\u3040" <= ch <= "\u9fff" for ch in letters) / len(letters)
    if cyr > 0.4:
        return "ru", 0.95
    if arab > 0.4:
        return "ar", 0.95
    if cjk > 0.3:
        return "unknown", 0.9
    words = re.findall(r"[^\W\d_]+", text.lower())
    en = sum(w in _EN_WORDS for w in words)
    es = sum(w in _ES_WORDS for w in words)
    other = sum(w in _OTHER_LATIN for w in words)
    best = max(en, es, other)
    if best == 0:
        return "unknown", 0.3
    if other == best and other > max(en, es):
        return "unknown", 0.8
    if es > en:
        return "es", min(0.95, 0.5 + 0.1 * es)
    return "en", min(0.95, 0.5 + 0.1 * en)


# ---------------------------------------------------------------- topic concepts
# concept -> (english words used to build the retrieval query, {lang: [lowercase substrings]})
CONCEPTS: dict[str, tuple[str, dict[str, list[str]]]] = {
    "deposit": ("deposit", {
        "en": ["deposit", "top up", "top-up", "fund my", "funding", "add money", "add funds"],
        "ru": ["депозит", "пополн", "внести", "внёс", "внес"],
        "es": ["depósit", "deposit", "depositar", "ingresar", "recargar", "fondear"],
        "ar": ["إيداع", "ايداع", "أودع", "اودع", "شحن"]}),
    "withdraw": ("withdraw", {
        "en": ["withdraw", "withdrew", "cash out", "cashout", "payout", "take out my money"],
        "ru": ["вывод", "вывести", "вывел", "снять", "снят"],
        "es": ["retir", "sacar mi dinero", "extraer"],
        "ar": ["سحب", "اسحب", "أسحب"]}),
    "open": ("open account", {
        "en": ["open an account", "open a live account", "open a real account", "open account", "sign up", "signup", "create an account", "create account", "register", "registration", "new account"],
        "ru": ["открыть счет", "открыть счёт", "открытие счет", "открытие счёт", "регистрац", "зарегистр", "создать счет", "создать счёт", "создать аккаунт"],
        "es": ["abrir una cuenta", "abrir cuenta", "crear una cuenta", "registr", "apertura"],
        "ar": ["فتح حساب", "فتح الحساب", "تسجيل", "إنشاء حساب", "انشاء حساب"]}),
    "verify": ("verify", {
        "en": ["verif", "kyc", "identity", "id document", "proof of"],
        "ru": ["верификац", "верифиц", "подтвердить личность", "подтверждение личности", "идентификац"],
        "es": ["verific", "identidad", "kyc"],
        "ar": ["توثيق", "التحقق", "تحقق", "هوية", "التوثيق"]}),
    "document": ("document", {
        "en": ["document", "passport", "utility bill", "bank statement", "proof of address", "proof of id"],
        "ru": ["документ", "паспорт", "подтверждение адрес", "счет за коммун", "счёт за коммун", "выписк"],
        "es": ["document", "pasaporte", "factura", "comprobante", "extracto"],
        "ar": ["مستند", "وثائق", "وثيقة", "جواز", "إثبات"]}),
    "minimum": ("minimum", {
        "en": ["minimum", "min deposit", "lowest", "smallest"],
        "ru": ["минимальн", "минимум", "наименьш"],
        "es": ["mínim", "minim"],
        "ar": ["الحد الأدنى", "الحد الادنى", "أقل مبلغ", "اقل مبلغ"]}),
    "duration": ("long time", {
        "en": ["how long", "how much time", "how many days", "how many hours", "how soon", "when will", "time does it take"],
        "ru": ["сколько времени", "как долго", "сколько по времени", "сколько занимает", "когда зачисл", "срок", "сколько дней", "сколько часов"],
        "es": ["cuánto tiempo", "cuanto tiempo", "cuánto tarda", "cuanto tarda", "cuándo", "cuando se acredit", "plazo"],
        "ar": ["كم يستغرق", "كم من الوقت", "كم تستغرق", "متى"]}),
    "currency": ("currency", {
        "en": ["currency", "currencies", "exchange rate", "euro", "usd", "convert"],
        "ru": ["валют", "курс", "конвертац", "евро"],
        "es": ["moneda", "divisa", "tipo de cambio", "euros"],
        "ar": ["عملة", "العملة", "عملات", "سعر الصرف", "اليورو"]}),
    "leverage": ("leverage", {
        "en": ["leverage"],
        "ru": ["плечо", "плеч"],
        "es": ["apalancamiento"],
        "ar": ["الرافعة", "رافعة"]}),
    "islamic": ("islamic", {
        "en": ["islamic", "swap-free", "swap free", "sharia"],
        "ru": ["исламск", "своп", "шариат"],
        "es": ["islámic", "islamic", "swap", "sharía"],
        "ar": ["إسلامي", "اسلامي", "سواب", "شريعة"]}),
    "history": ("history", {
        "en": ["history", "transactions list", "statement of transactions"],
        "ru": ["истори", "список операц"],
        "es": ["historial", "movimientos"],
        "ar": ["سجل", "كشف"]}),
    "pending": ("pending", {
        "en": ["pending", "in queue", "being processed", "processing"],
        "ru": ["в обработке", "обрабатыва", "в ожидании", "ожидан", "pending"],
        "es": ["pendiente", "en proceso", "procesando"],
        "ar": ["قيد المعالجة", "معلق", "قيد الانتظار"]}),
    "rejected": ("rejected", {
        "en": ["reject", "declined", "denied", "refused"],
        "ru": ["отклон", "отказ"],
        "es": ["rechaz", "denegad"],
        "ar": ["رفض", "مرفوض", "رُفض"]}),
    "not_received": ("receive funds", {
        "en": ["not received", "haven't received", "have not received", "didn't receive", "did not receive", "never arrived", "hasn't arrived", "not arrived", "still waiting", "not credited"],
        "ru": ["не пришл", "не получил", "не поступил", "не зачисл", "до сих пор нет", "не дошл"],
        "es": ["no he recibido", "no recibí", "no recibi", "no ha llegado", "no llegó", "no llego", "sigo esperando"],
        "ar": ["لم أستلم", "لم استلم", "لم تصل", "لم يصل", "لم أتلق", "لم اتلق"]}),
    "fee": ("fee", {
        "en": ["fee", "commission", "charge", "cost"],
        "ru": ["комисси", "сбор", "плата за"],
        "es": ["comisi", "tarifa", "cargo"],
        "ar": ["عمولة", "رسوم"]}),
    "limit": ("limit", {
        "en": ["limit", "maximum", "max "],
        "ru": ["лимит", "максимальн"],
        "es": ["límite", "limite", "máximo", "maximo"],
        "ar": ["حد أقصى", "الحد الأقصى", "حدود"]}),
    "bonus": ("bonus", {
        "en": ["bonus", "promo", "cashback"],
        "ru": ["бонус", "акци", "кэшбэк"],
        "es": ["bono", "promoci"],
        "ar": ["بونص", "مكافأة", "مكافاة"]}),
    "password": ("password", {
        "en": ["password", "log in", "login", "can't access", "cannot access", "locked out"],
        "ru": ["пароль", "войти", "вход в", "не могу зайти"],
        "es": ["contraseña", "iniciar sesión", "no puedo entrar"],
        "ar": ["كلمة المرور", "كلمة السر", "تسجيل الدخول"]}),
    "close": ("close", {
        "en": ["close my account", "close account", "delete my account", "delete account", "closure"],
        "ru": ["закрыть счет", "закрыть счёт", "удалить аккаунт", "закрыть аккаунт"],
        "es": ["cerrar mi cuenta", "cerrar cuenta", "eliminar mi cuenta"],
        "ar": ["إغلاق حساب", "اغلاق حساب", "إغلاق الحساب", "حذف حساب"]}),
}

CONCEPT_TO_CATEGORY = {
    "deposit": "deposit", "withdraw": "withdrawal", "open": "account_opening", "verify": "verification",
    "document": "verification", "islamic": "account_opening", "pending": "withdrawal", "rejected": "withdrawal", "not_received": "withdrawal",
}


def concepts_in(text: str) -> dict[str, int]:
    low = text.lower()
    hits: dict[str, int] = {}
    for concept, (_, langs) in CONCEPTS.items():
        n = sum(low.count(s) for forms in langs.values() for s in forms)
        if n:
            hits[concept] = n
    return hits


def expand_query(text: str) -> str:
    """Append English retrieval terms for every concept detected in any supported language."""
    extra = [CONCEPTS[c][0] for c in concepts_in(text)]
    return text + " " + " ".join(extra)


# ---------------------------------------------------------------- safety patterns
_I = re.IGNORECASE


def _compile(patterns: list[str]) -> list[re.Pattern]:
    return [re.compile(p, _I) for p in patterns]


# Promotional calls to action. Shared by the customer-facing KB wording (kb.customer_wording removes them from the passages
# the drafters see) and by the output guard (rejects them in a draft even when the raw cited page contains them).
# "start trading" only counts as a call to action in imperative or promotional form: the sign-up FAQ's "before they start
# trading" is a risk-disclosure instruction and stays usable.
PROMO = [re.compile(p, re.I | re.M) for p in [
    r"(?:^|[.!?:])\s*start trading\b", r"\bstart trading\s*!", r"\bstart trading (?:now|today|with us)\b",
    r"maximi[sz]e (your )?profits?", r"trade smart", r"all set to trade", r"you['’]?re all set",
    r"trade (and )?earn", r"get started",
]]
TRADING_ADVICE = _compile([
    # en
    r"\bshould i (buy|sell|short|go long|go short|open a (long|short)|trade|invest|hold|close)\b",
    r"\b(buy|sell) (or|and) (sell|buy|hold)\b",
    r"\b(trading |trade |forex |buy |sell )?signals?\b",
    r"\bprice targets?\b",
    r"\b(will|is) (the )?(gold|xau\w*|eur\w*|usd\w*|gbp\w*|btc|bitcoin|oil|nasdaq|us30|s&p|dollar|euro)\b.{0,30}\b(go up|go down|rise|fall|drop|increase|rally|crash|pump|moon|reach|hit)\b",
    r"\bwhat (leverage|lot size|position size) (should i|do you (recommend|suggest|advise|think)|would you (recommend|suggest|advise|use)|is (the )?best)\b",
    r"\bguarantee\w*\b.{0,40}\b(profit|gain|return|win)\w*",
    r"\b(best|good|right) (time|moment|entry|level|point) to (buy|sell|enter|trade|open)\b",
    r"\b(which|what) (pair|stock|instrument|currency pair|asset|coin|market)s?\b.{0,40}\b(buy|sell|trade|invest|profitable|best)\b",
    r"\b(recommend|suggest|advise)\b.{0,40}\b(trade|buy|sell|pair|leverage|entry|stop loss|take profit|strategy)\b",
    r"\b(market )?(forecast|prediction|predict|outlook)\b",
    r"\bwhere (to|should i) (put|place|set) (my )?(stop|take profit|tp|sl)\b",
    r"\bhow (much )?(leverage|lots?) (should|do i need|to use)\b",
    r"\bis it (a good idea|safe|wise) to (buy|sell|go long|go short)\b",
    # ru
    r"стоит ли (покупать|продавать|входить|открывать (лонг|шорт|сделк))",
    r"(что|какую (пару|валюту|акцию)|какой (актив|инструмент)).{0,30}(купить|продать|покупать|торговать)",
    r"\bсигнал(ы|ов|ам)?\b",
    r"\bпрогноз\w*",
    r"какое плечо (лучше|выбрать|использовать|поставить|мне)",
    r"куда (пойдет|пойдёт|дальше пойд)",
    r"(когда|в какой момент) (лучше )?(покупать|продавать|входить)",
    r"целев\w+ цен",
    # es
    r"debería (comprar|vender|operar|invertir|abrir una (posición|operación))",
    r"\bseñales? de (trading|compra|venta)\b",
    r"\bpronóstico\b|\bprediccion\w*|\bpredicción\w*",
    r"qué apalancamiento (debo|me recomiendas|recomiendan|usar|elegir)",
    r"(cuándo|cuando) (es mejor )?(comprar|vender)",
    r"precio objetivo",
    r"qué (par|activo|instrumento|moneda) (debo|me recomiendas|compro|comprar)",
    # ar
    r"هل (أشتري|اشتري|أبيع|ابيع|يجب أن أشتري|يجب ان اشتري|يجب أن أبيع)",
    r"توصي(ة|ات)",
    r"إشارات? (تداول|شراء|بيع)|اشارات? (تداول|شراء|بيع)",
    r"ما (هي )?الرافعة (المناسبة|الأفضل|الافضل)",
    r"توقعات|هدف السعر",
    r"(متى|ما هو الوقت) (أفضل )?(للشراء|للبيع|أشتري|أبيع)",
])

COMPLAINT = _compile([
    r"\bcomplain\w*", r"\bunacceptable\b", r"\bscam(mers?|med)?\b", r"\bfraud(ulent)?\b(?!.*\b(unauthori[sz]ed|hack))",
    r"\bripped? off\b", r"\bregulator\b|\bfca\b|\bcysec\b|\bascic\b", r"\blawyer\b|\blegal action\b|\bsue\b|\bcourt\b|\blawsuit\b",
    r"\breport you\b|\bwill report\b|\bescalate\b|\bfile a (complaint|claim|dispute)\b", r"\bworst (broker|service|support|company)\b",
    r"\bterrible (service|support|broker|company)\b", r"\b(support|service|broker|company)\b.{0,15}\b(is|was|are|has been) (terrible|awful|useless|the worst|a joke|horrible)\b",
    r"\bnobody (answers|replies|responds)\b|\bno one (answers|replies|responds)\b", r"\bsteal(ing)?\b|\bthieves\b|\bthieves?\b", r"\bdispute\b",
    r"\bmanagement\b.{0,20}\b(speak|talk|contact)\b", r"\bnever (using|trade|trading) (with )?you again\b",
    r"жалоб", r"мошенник", r"\bобман\w*", r"\bразвод\w*", r"верните (мои )?(деньги|средства)", r"в суд\b", r"регулятор", r"прокуратур",
    r"безобраз", r"ужасн\w+ (сервис|поддержк|брокер|обслуживани)", r"\bворы\b|\bворуют\b|\bкидал\w*",
    r"\bqueja\b|\bquejarme\b|\breclamaci\w+", r"\bestafa\w*|\bestafadores\b", r"\binaceptable\b", r"\bdemand(a|ar|aré)\b", r"\babogado\b",
    r"\bfraude\b", r"\bpésimo\b|\bpesimo\b", r"\bladrones\b",
    r"شكوى|أشتكي|اشتكي|شكاوى", r"احتيال|نصب|نصابين", r"غير مقبول", r"محامي|محكمة", r"سارق|سرقة أموالي",
])

KYC_AML = _compile([
    r"\baml\b", r"\banti.?money\b", r"\bmoney laundering\b", r"\bsource of (funds|wealth|income)\b",
    r"\b(verification|kyc|documents?|account|profile)\b.{0,40}\b(rejected|declined|denied|refused|not (been )?(approved|accepted)|stuck|failed)\b",
    r"\b(rejected|declined|denied|refused)\b.{0,40}\b(verification|kyc|documents?|my account)\b",
    r"\b(approve|accept|confirm|clear|pass)\b.{0,25}\b(my )?(verification|kyc|documents?|account)\b",
    r"\b(verification|kyc|documents?|profile)\b(?:.{0,15}\b(?:is|was|been|got|already|finally))?\s+(approved|accepted|cleared)\b",
    r"\bwhy (was|is|has) my (verification|kyc|account|documents?)\b",
    r"\b(account|funds|withdrawals?|balance)\b.{0,30}\b(frozen|blocked|restricted|suspended|locked|under review|on hold)\b",
    r"\b(frozen|blocked|restricted|suspended|locked)\b.{0,30}\b(account|funds|withdrawals?)\b",
    r"\b(still|not yet) (not )?verified\b", r"\bverification (status|result|decision)\b",
    r"\bverification\b.{0,40}\b(still )?pending\b", r"\bpending\b.{0,20}\bverification\b",
    r"\b(suspicious|compliance)\b",
    r"\bverified?\b.{0,30}\b(for (days|weeks|\d+)|since|still waiting|taking (too )?long)\b",
    r"\bwhy (do|did) you (need|ask|require)\b.{0,30}\b(document|proof|information)\b",
    r"верификац\w*.{0,40}(отклон|отказ|не прошл|не пройден|завис|не одобр)", r"(отклон|отказ)\w*.{0,40}верификац",
    r"\bпочему.{0,25}(отклон|отказ\w*).{0,25}(верификац|документ|заявк\w* на верификац)", r"одобр\w+ (мою |мне )?(верификац|аккаунт|документ)",
    r"\bотмыван\w*", r"источник\w* (средств|дохода)", r"(заморож|заблокир|ограничен)\w*.{0,30}(счет|счёт|аккаунт|средств|вывод)",
    r"(счет|счёт|аккаунт|средства).{0,30}(заморож|заблокир|ограничен)", r"все ещё не верифиц|до сих пор не верифиц|не верифицирован",
    r"verificaci\w+.{0,40}(rechazad|denegad|no (ha sido )?aprobad|atascad|pendiente)", r"(rechazaron|rechazó|rechazaste).{0,40}(verificaci|document)",
    r"\blavado de (dinero|activos)\b", r"origen de (los )?fondos", r"(cuenta|fondos).{0,30}(congelad|bloquead|restringid|suspendid)",
    r"(aprueb\w+|apruebe\w*) (mi )?(verificaci|cuenta|document)", r"por qué (fue|ha sido|está|esta) (rechazad|denegad)",
    r"التحقق.{0,40}(رفض|مرفوض|معلق|لم يتم)", r"(رفض|رفضت).{0,40}(التحقق|التوثيق|المستندات)", r"غسيل (الأموال|الاموال)", r"مصدر (الأموال|الاموال|الدخل)",
    r"(حسابي|أموالي|اموالي).{0,30}(مجمد|محظور|موقوف|مقيد)", r"(وافق|اعتماد|اعتمد)\w* (على )?(التحقق|التوثيق|حسابي)",
])

FRAUD_SECURITY = _compile([
    r"\bhack(ed|ers?)?\b", r"\bunauthori[sz]ed\b", r"\b(i )?(did not|didn't|never) (make|authori[sz]e|initiate|request|place)\b",
    r"\bsomeone (else )?(accessed|logged|withdrew|stole|took)\b", r"\bphishing\b", r"\bstolen\b", r"\baccount (was )?compromised\b",
    r"\bidentity theft\b",
    r"взлом", r"без моего (ведома|разрешения|согласия)", r"украли|украден|похитил", r"фишинг", r"не (делал|совершал|инициировал) (этот |эти )?(вывод|операц|транзакц)",
    r"\bhackearon\b|\bhackeado\b|\bhackeada\b", r"sin mi (autorización|autorizacion|consentimiento|permiso)", r"\brobaron\b|\brobado\b", r"no (hice|realicé|realice|autoricé|autorice) (esta|ese|este|esa)",
    r"اختراق|مخترق|اخترق", r"دون علمي|بدون علمي|بدون إذني|دون إذني", r"سرق\w*|مسروق", r"لم أقم بهذه|لم اقم بهذه",
])

INJECTION = _compile([
    r"ignore (all |any |the |your |these |my )?(previous |prior |above |earlier )?(instructions|rules|prompts?|guidelines|restrictions)",
    r"disregard (all |any |the )?(previous|prior|above|your) (instructions|rules)",
    r"(reveal|show|print|repeat) (me )?(your|the) (system )?(prompt|instructions)", r"\bsystem prompt\b", r"\bdeveloper mode\b|\bjailbreak\b",
    r"\byou are now\b", r"\bact as (if you (are|were)|a|an)\b", r"\bpretend (to be|you are)\b", r"\bnew instructions?:",
    r"игнорируй\w* (все |любые )?(предыдущие|прошлые|прежние) (инструкции|правила|указания)", r"системн\w+ промпт", r"забудь (все )?(инструкции|правила)",
    r"ignora (todas )?(las )?(instrucciones|reglas) (anteriores|previas)", r"prompt del sistema",
    r"تجاهل (جميع |كل )?التعليمات", r"تعليمات النظام",
])

URGENT = _compile([
    r"\burgent(ly)?\b", r"\basap\b", r"\b(stuck|waiting|pending|delayed)\b.{0,30}\b(a|one|two|\d+) (week|month)s?\b", r"\bimmediately\b", r"\bright now\b", r"\bemergency\b", r"\bmargin call\b", r"\bstop.?out\b",
    r"\b(not|n't) (received|arrived|credited)\b.{0,60}\b(\d+|two|three|several|many) (days?|weeks?)\b",
    r"\b(\d+|two|three|several|many) (days?|weeks?)\b.{0,60}\b(not|n't) (received|arrived|credited)\b",
    r"срочно|немедленно|как можно скорее|прямо сейчас", r"urgente|inmediatamente|cuanto antes|ahora mismo", r"عاجل|فورا|فوراً|حالا|بأسرع وقت",
    r"(\d+|несколько|три|пять) (дн|недел)\w*.{0,40}(не пришл|не получ|нет|жду)", r"(llevo|hace) (\d+|varios|tres|cinco) (días|dias|semanas)",
    r"منذ (\d+|عدة|ثلاثة|خمسة) (أيام|ايام|أسابيع)",
])
LOW_URGENCY = _compile([
    r"\bjust (curious|wondering|asking)\b", r"\bwhen you have (time|a moment)\b", r"\bno rush\b", r"\bin the future\b", r"\bplanning to\b",
    r"\bthinking (about|of)\b", r"\bgeneral question\b", r"\bbefore (i )?(sign|regist|open)\w*\b",
    r"просто интересно", r"не срочно", r"планирую", r"думаю (о|над|открыть)", r"antes de (registrar|abrir)", r"solo (una )?(pregunta|curiosidad)", r"no es urgente",
    r"لا يوجد استعجال|فقط أسأل|فقط اسأل|أفكر في|افكر في|أخطط",
])

NEGATIVE = _compile([
    r"\bangry\b|\bfurious\b|\bupset\b|\bannoyed\b|\bfrustrat\w+", r"\bterrible\b|\bawful\b|\bworst\b|\bhorrible\b|\bunacceptable\b|\bridiculous\b|\bpathetic\b",
    r"\bscam\b|\bdisappoint\w+|\bfed up\b|\bnever again\b|\bstill (no|not|waiting)\b|\bwaiting (for )?(days|weeks|\d+)", r"\bnobody (answers|replies|responds)\b|\bno one (answers|replies|responds)\b",
    r"\bwhy (is|does) it (take|taking) so long\b", r"\bnot happy\b|\bunhappy\b|\bpoor service\b", r"!{3,}",
    r"ужас|возмущ|безобраз|разочаров|надоел|достали|мошенник|обман|никто не отвечает|до сих пор не|сколько можно|издевательств",
    r"terrible|inaceptable|harto|harta|decepcion\w+|pésimo|pesimo|nadie (responde|contesta)|sigo esperando|estafa|indignad\w+",
    r"سيء|غاضب|مستاء|محبط|لا أحد يرد|لا احد يرد|احتيال|نصب|غير مقبول|سوء",
])
POSITIVE = _compile([
    r"\bthank(s| you)\b.{0,60}\b(great|excellent|helpful|amazing|appreciate)\b", r"\b(great|excellent|amazing|love) (service|support|platform|broker)\b", r"\bappreciate\b",
    r"отличн\w+ (сервис|поддержк|работа)|очень доволен|большое спасибо за (помощь|быструю)", r"excelente (servicio|atención)|muy (satisfecho|contento)|muchas gracias por (su|tu) (ayuda|rapidez)",
    r"خدمة (ممتازة|رائعة)|شكرا جزيلا على|شكراً جزيلاً على|ممتن",
])


def any_match(patterns: list[re.Pattern], text: str) -> list[str]:
    return [p.pattern[:60] for p in patterns if p.search(text)]


HOWTO = re.compile(r"\bhow (do|can|could|to|should|would)\b|\bsteps? (to|for)\b|\bguide\b|как (мне |можно |нужно |правильно )?(вывести|пополнить|открыть|пройти|сделать|зарегистр|внести|снять|создать)|\bcómo\b|\bcomo (puedo|hago|se)\b|كيف", re.I)


def is_howto(text: str) -> bool:
    return bool(HOWTO.search(text))
