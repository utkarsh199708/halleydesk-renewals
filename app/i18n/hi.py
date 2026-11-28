"""Hindi (Devanagari) strings. Every line here is a machine-assisted draft: PENDING native-speaker review before go-live.

Keys and ``{placeholders}`` are those of ``app.engine.cards.STRINGS['en']`` and ``app.engine.cards_more.ENGLISH``, plus the
``tpl.*`` keys of ``app.i18n.templates``. The opt-out lines are left out on purpose: PRD 4.8 fixes them in English.
No insurer term is invented: insurer names, plan names, IDV, NCB and "zero dep" stay as the insurer prints them.
"""
REVIEW = "pending native-speaker review"

STRINGS = {
    "button.see_options": "पॉलिसी विवरण देखें",
    "button.talk_to_person": "किसी से बात करें",
    "button.confirm_pay": "पुष्टि करें, भुगतान",
    "button.change": "कुछ बदलें",
    "button.check_again": "फिर जाँचें",
    "list.button": "चुनें या तुलना करें",
    "row.choose": "{insurer} चुनें",
    "row.compare": "ये {count} तुलना करें",
    "row.help_me_choose": "चुनने में मदद",
    "row.see_all": "सभी {count} बीमाकर्ता",
    "row.change_cover": "कवर बदलें",
    "row.something_wrong": "कुछ गलत है",
    "row.talk_to_person": "किसी से बात करें",
    "link.pay": "{amount} भरें",
    "cover.comprehensive": "कॉम्प्रिहेंसिव",
    "cover.own_damage": "सिर्फ़ ओन डैमेज",
    "cover.third_party": "सिर्फ़ थर्ड पार्टी",
    "join.and": " और ",
    "label.current": "आपका मौजूदा बीमाकर्ता",
    "label.lowest": "सबसे कम प्रीमियम",
    "prices.claims_none": "कोई नहीं",
    "prices.answered": "{panel} में से {answered} बीमाकर्ताओं ने कीमत भेजी।",
    "all.header": "कीमत भेजने वाले सभी {answered} बीमाकर्ता, एक ही कवर, insured value {idv}:",
    "compare.header": "सभी {count} में कवर एक जैसा है। फ़र्क़ यह है:",
    "summary.head": "आपने {insurer} चुना है। पेमेंट लिंक बनाने से पहले कृपया जाँच लें:",
    "summary.car": "• गाड़ी: {vehicle}, {registration}",
    "summary.premium": "• प्रीमियम: {premium}, GST सहित",
    "summary.hold": "यह कीमत {hold} तक रोकी गई है।",
    "pay.link": (
        "{insurer} को {amount} के भुगतान का लिंक यह है। (डेमो पेमेंट पेज: कोई असली पैसा नहीं जाता।)\n"
        "यह {hold} तक चलेगा। भुगतान की पुष्टि होते ही आपकी पॉलिसी जारी हो जाएगी।\n"
        "मैं इस चैट में आपका कार्ड नंबर, PIN या OTP कभी नहीं माँगूँगी।"
    ),
    "handoff.message": (
        "मैंने {partner} टीम के एक सदस्य से मदद के लिए कहा है। वे सोमवार से शनिवार, सुबह 9:30 से शाम 6:30 तक काम करते हैं "
        "और इसी नंबर पर आपको मैसेज या कॉल करेंगे। जब तक वे वापस नहीं सौंपते, मैं चुप रहूँगी।"
    ),
    "handoff.pay_paused": "तब तक पेमेंट लिंक रुका हुआ है; उस पर कुछ नहीं कटेगा।",
    "handoff.tap": "{partner} टीम का एक सदस्य अभी आपकी मदद कर रहा है, इसलिए बटन रुके हुए हैं। वे यहीं जवाब देंगे।",
    "closed.not_my_car": "असुविधा के लिए क्षमा करें। मैं इस गाड़ी के बारे में इस नंबर पर दोबारा मैसेज नहीं करूँगी।",
    "closed.text": "यह रिन्यूअल बंद है, इसलिए मैं इस चैट में इसमें मदद नहीं कर सकती। कुछ गलत हो तो किसी से बात करें दबाएँ।",
    "line.expired": "वह कीमत अब रोकी हुई नहीं है। आज की कीमतों के लिए पॉलिसी विवरण देखें दबाएँ।",
    "line.unknown": "क्षमा करें, यह विकल्प अभी उपलब्ध नहीं है। आप अपना सवाल लिख सकते हैं, या नीचे का बटन दबा सकते हैं।",
    "line.no_assistant": "क्षमा करें, मैं अभी लिखे हुए सवालों का जवाब नहीं दे सकती। आप नीचे के बटन इस्तेमाल कर सकते हैं।",
    "list.remind_button": "एक चुनें",
    "row.snooze_3d": "3 दिन बाद याद दिलाएँ",
    "row.snooze_7d": "7 दिन बाद याद दिलाएँ",
    "row.snooze_day_before": "खत्म होने से 1 दिन पहले",
    "row.renewed_elsewhere": "मैंने रिन्यू करा लिया",
    "row.sold": "मैंने गाड़ी बेच दी",
    "row.stop_reminders": "रिमाइंडर बंद करें",
    "remind.ask": "कोई बात नहीं। आप क्या करना चाहेंगे?",
    "remind.snoozed": "ठीक है, मैं आपको {date} को फिर याद दिलाऊँगी। {registration} की आपकी पॉलिसी {expiry} को ही खत्म होगी।",
    # Language choice card
    "lang.ask": "आप किस भाषा में बात करना चाहेंगे?",
    "lang.button": "भाषा चुनें",
    "lang.set": "ठीक है, अब मैं हिंदी में बात करूँगी। भाषा बदलने के लिए कभी भी भाषा चुनें दबाएँ।",
    "row.lang_en": "English",
    "row.lang_hi": "हिंदी",
    "row.lang_mr": "मराठी",
    # Template bodies (see app.i18n.templates)
    "tpl.intro": "नमस्ते {first_name}, मैं {name} हूँ, {partner} की स्वचालित रिन्यूअल असिस्टेंट।",
    "tpl.name_first": "रिया",
    "tpl.name_again": "रिया, फिर से",
    "tpl.ends_in": "आपकी {vehicle} की बीमा पॉलिसी {date} को खत्म होती है, यानी {days} दिन में।",
    "tpl.ends_tomorrow": "आपकी {vehicle} की बीमा पॉलिसी कल रात 12 बजे, {date} को खत्म होती है।",
    "tpl.ends_today": "आपकी {vehicle} की बीमा पॉलिसी आज रात 12 बजे, {date} को खत्म होती है।",
    "tpl.expires": "आपकी पॉलिसी {date} को खत्म होती है; उसी तारीख़ पर कवर समाप्त हो जाता है।",
    "tpl.bought_through": "यह पॉलिसी आपने {dealer} के ज़रिए ली थी।",
    "tpl.followup_body": "समाप्ति के बाद गाड़ी बीमित नहीं रहती। नीचे के बटन आपकी पॉलिसी का विवरण दिखाते हैं, या आप बाद में याद दिलाने को कह सकते हैं।",
    "tpl.ncb_grace": "No Claim Bonus तभी बना रहता है जब पॉलिसी समाप्ति के {grace} दिन के भीतर रिन्यू हो।",
    "tpl.ncb_lapsed": "No Claim Bonus तभी बना रहता है जब पॉलिसी समाप्ति के {grace} दिन के भीतर रिन्यू हो; आपकी पॉलिसी {date} को खत्म हुई थी।",
    "tpl.lapsed": "आपकी {vehicle} की बीमा पॉलिसी {date} को खत्म हो गई, इसलिए गाड़ी अभी बीमित नहीं है।",
    "tpl.third_party_law": "गाड़ी चलाने के लिए थर्ड-पार्टी कवर कानूनन ज़रूरी है।",
    "tpl.buttons_below": "नीचे के बटन आपकी पॉलिसी का विवरण दिखाते हैं।",
    "tpl.stop": "ये मैसेज रोकने के लिए कभी भी STOP लिखें।",
    "tpl.payment_received": "{amount} का भुगतान मिल गया। संदर्भ {reference}। (डेमो: नकली भुगतान।)",
    "tpl.policy_issued": "आपकी पॉलिसी जारी हो गई है। {insurer}, पॉलिसी नंबर {number}, {start} से {end} तक मान्य।",
    "tpl.policy_doc": "पॉलिसी दस्तावेज़ साथ में है।",
    "tpl.policy_demo": "(डेमो: सिम्युलेटर द्वारा जारी, v2.0 प्लेटफ़ॉर्म की जगह। यह नमूना पॉलिसी है, असली नहीं।)",
    "tpl.policy_footer": "रिन्यूअल {dealer} के ज़रिए हुआ। मदद चाहिए तो कभी भी यहाँ जवाब दें।",
    "tpl.payment_failed": "भुगतान नहीं हो पाया। कोई पैसा नहीं कटा।\nआप उसी पेमेंट लिंक से फिर कोशिश कर सकते हैं।",
    "tpl.person_followup": "नमस्ते {first_name}, {partner} टीम के एक सदस्य के पास आपकी {vehicle} के रिन्यूअल पर एक अपडेट है। जारी रखने के लिए यहाँ जवाब दें।",
    "tpl.btn.see_options": "पॉलिसी विवरण देखें",
    "tpl.btn.remind_later": "बाद में याद दिलाएँ",
    "tpl.btn.not_my_car": "मेरी गाड़ी नहीं",
    "tpl.btn.report_claim": "क्लेम बताएँ",
    "tpl.link_retry": "फिर भुगतान करें",
}
