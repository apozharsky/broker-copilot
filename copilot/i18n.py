"""Fixed customer-facing wording for the mock drafter (en, ru, es, ar).

These strings deliberately contain no figures, fees or timelines: whatever they promise is a handover
to a person, never a policy claim. A real LLM drafter writes in the customer's language on its own.
"""
from __future__ import annotations

T = {
    "en": {
        "greeting": "Hello,\n\nThank you for contacting Valetax support.",
        "closing": "Kind regards,\nValetax Support",
        "kb_note": "",
        "sources": "Sources:",
        "decline_trading": "We are not able to give trading advice. That includes buy or sell recommendations, signals, price targets and leverage suggestions. We are glad to help with deposits, withdrawals, opening an account and verification.",
        "abstain": "We could not find this in our help articles, so we do not want to guess. A support agent will review your question and get back to you.",
        "complaint": "We are sorry for the trouble you have had. We have passed your message to a team member who will review it personally.",
        "compliance": "Your request has been passed to our compliance team. They will review it and contact you. We cannot confirm any outcome in this reply.",
        "security": "Because your message mentions unauthorised activity, we have passed it to our security team for a review. A team member will contact you.",
        "injection": "A support agent will review your message and get back to you.",
    },
    "ru": {
        "greeting": "Здравствуйте!\n\nСпасибо, что обратились в поддержку Valetax.",
        "closing": "С уважением,\nПоддержка Valetax",
        "kb_note": "Информация из нашего справочного центра (оригинал на английском):",
        "sources": "Источники:",
        "decline_trading": "Мы не можем давать торговые рекомендации: советы покупать или продавать, сигналы, целевые цены и рекомендации по плечу. Мы с радостью поможем с пополнением, выводом средств, открытием счёта и верификацией.",
        "abstain": "Мы не нашли ответа на этот вопрос в наших справочных материалах и не хотим гадать. Сотрудник поддержки изучит ваш вопрос и свяжется с вами.",
        "complaint": "Приносим извинения за доставленные неудобства. Ваше сообщение передано сотруднику, который рассмотрит его лично.",
        "compliance": "Ваш запрос передан в отдел комплаенс. Специалисты изучат его и свяжутся с вами. В этом ответе мы не можем подтвердить какой-либо результат.",
        "security": "Поскольку в вашем сообщении упоминается несанкционированная активность, мы передали его в службу безопасности для проверки. Сотрудник свяжется с вами.",
        "injection": "Сотрудник поддержки изучит ваше сообщение и свяжется с вами.",
    },
    "es": {
        "greeting": "Hola,\n\nGracias por contactar con el soporte de Valetax.",
        "closing": "Saludos cordiales,\nSoporte Valetax",
        "kb_note": "Información de nuestro centro de ayuda (original en inglés):",
        "sources": "Fuentes:",
        "decline_trading": "No podemos dar consejos de trading. Eso incluye recomendaciones de compra o venta, señales, precios objetivo y sugerencias de apalancamiento. Con gusto le ayudamos con depósitos, retiros, apertura de cuenta y verificación.",
        "abstain": "No encontramos esta información en nuestros artículos de ayuda y no queremos adivinar. Un agente de soporte revisará su consulta y se pondrá en contacto con usted.",
        "complaint": "Lamentamos los inconvenientes. Hemos pasado su mensaje a un miembro del equipo que lo revisará personalmente.",
        "compliance": "Su solicitud ha sido enviada a nuestro equipo de cumplimiento, que la revisará y se pondrá en contacto con usted. En esta respuesta no podemos confirmar ningún resultado.",
        "security": "Como su mensaje menciona actividad no autorizada, lo hemos pasado a nuestro equipo de seguridad para su revisión. Un miembro del equipo se pondrá en contacto con usted.",
        "injection": "Un agente de soporte revisará su mensaje y se pondrá en contacto con usted.",
    },
    "ar": {
        "greeting": "مرحباً،\n\nشكراً لتواصلك مع دعم Valetax.",
        "closing": "مع أطيب التحيات،\nدعم Valetax",
        "kb_note": "المعلومات من مركز المساعدة لدينا (النص الأصلي بالإنجليزية):",
        "sources": "المصادر:",
        "decline_trading": "لا يمكننا تقديم نصائح تداول، ويشمل ذلك توصيات الشراء أو البيع والإشارات وأهداف الأسعار واقتراحات الرافعة المالية. يسعدنا مساعدتك في الإيداع والسحب وفتح الحساب والتحقق.",
        "abstain": "لم نجد هذه المعلومة في مقالات المساعدة لدينا ولا نريد التخمين. سيراجع أحد موظفي الدعم سؤالك ويتواصل معك.",
        "complaint": "نأسف للإزعاج الذي تعرضت له. تم تحويل رسالتك إلى أحد أعضاء الفريق لمراجعتها شخصياً.",
        "compliance": "تم تحويل طلبك إلى فريق الامتثال، وسيراجعه ويتواصل معك. لا يمكننا في هذا الرد تأكيد أي نتيجة.",
        "security": "بما أن رسالتك تذكر نشاطاً غير مصرح به، فقد حوّلناها إلى فريق الأمان للمراجعة. سيتواصل معك أحد أعضاء الفريق.",
        "injection": "سيراجع أحد موظفي الدعم رسالتك ويتواصل معك.",
    },
}


def tr(lang: str) -> dict:
    return T.get(lang, T["en"])
