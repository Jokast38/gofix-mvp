"""GOFIX VISION rules: trades a photo case can lead to, safety rules, qualification questions, texts (fr/ar/en).

Business validation required: the trade list and the safety rules below must be reviewed by GoFix before a public
launch (cahier VISION §5: "tests de sécurité et validation métier obligatoires"). Keep every rule conservative: a
false alarm costs a warning, a missed danger can cost a life.
"""

# Trades a domestic photo case can be routed to (taxonomy keys). Anything else -> "analysis not conclusive" + manual choice.
TRADES = ["plumber", "electrician", "air_conditioning", "appliance_repair", "locksmith", "carpenter", "mason", "painter",
          "tiler", "welder", "gardening", "cleaning", "network_installer", "computer_repair", "phone_repair",
          "car_mechanic", "bodywork", "moto_repair"]

CONFIDENCE_MIN = 0.65  # below: ask for details or a manual choice (cahier §5)
TEXT_ENGINE_MAX = 0.85  # V1 reads the description only: never claim more
IMAGE_ENGINE_MAX = 0.90  # photo model (+ description): still never a certainty

# Safety rules, checked on the description AND on the answers, before anything else. Normalised text (lowercase,
# no accents): see services.intent.norm. "urgent" stops all technical advice and shows the emergency message.
SAFETY_RULES = [
    ("gas", "urgent", ["odeur de gaz", "fuite de gaz", "ca sent le gaz", "sent le gaz", "gas smell", "smell of gas", "smells of gas",
                       "gas leak", "ريحة الغاز", "رائحة الغاز", "تسرب الغاز", "ريحة القاز", "ri7et el gaz", "riht el gaz"]),
    # A gas appliance without smell or leak: no alarm, but no do-it-yourself advice either.
    ("gas_appliance", "caution", ["gaz", "bonbonne", "butane", "propane", "gas", "غاز", "قاز", "بوطة", "la gaz"]),
    ("fire", "urgent", ["fumee", "feu", "incendie", "brule", "flamme", "ca brule", "odeur de brule", "carbonise",
                        "smoke", "fire", "burning", "flames", "burnt", "scorched",
                        "دخان", "حريق", "نار", "يحرق", "محروق", "تحرق", "الدخان", "النار"]),
    ("electric", "urgent", ["etincelle", "etincelles", "cable denude", "fil denude", "fils denudes", "court circuit",
                            "electrocute", "electrocution", "prise brulee", "prise fondue", "ca grésille", "ca gresille", "arc electrique",
                            "spark", "sparks", "exposed wire", "bare wire", "live wire", "short circuit", "electric shock",
                            "شرارة", "شرار", "سلك عريان", "الضو ضربني", "ضربني الضو", "كهرباء ضربتني", "الصعقة", "تماس كهربائي"]),
    ("structure", "urgent", ["effondrement", "effondre", "s effondre", "plafond qui tombe", "plafond tombe", "mur qui penche",
                             "fissure qui s agrandit", "fissures qui s agrandissent", "balcon fissure",
                             "collapse", "collapsing", "ceiling falling", "wall leaning", "crack getting bigger", "structural",
                             "انهيار", "طاح السقف", "السقف راهو طايح", "الحيط مايل", "شقوق كبار", "تشقق الحيط"]),
    ("water_electric", "urgent", ["eau sur la prise", "eau dans le tableau", "eau sur le compteur", "inondation pres du compteur",
                                  "water on the socket", "water in the fuse box", "الما في البريز", "الماء في العداد"]),
    ("flood", "caution", ["inondation", "inonde", "degat des eaux", "plafond qui goutte", "flood", "flooded", "water damage",
                          "فيضان", "غرقت الدار", "الما طالع بزاف"]),
]

# Answers that raise the safety level on their own: (question id, answer) -> (reason, level)
SAFETY_ANSWERS = {("gas_smell", "yes"): ("gas", "urgent"), ("burn_marks", "yes"): ("electric", "urgent"),
                  ("cracks", "yes"): ("structure", "urgent")}

_YES_NO = {"fr": {"yes": "Oui", "no": "Non"}, "ar": {"yes": "نعم", "no": "لا"}, "en": {"yes": "Yes", "no": "No"}}
_YES_NO_UNKNOWN = {lang: {**v, "unknown": {"fr": "Je ne sais pas", "ar": "لا أعرف", "en": "I don't know"}[lang]} for lang, v in _YES_NO.items()}

# Question bank: id -> (texts per language, options per language). Options are ids; labels are localised.
QUESTIONS = {
    "since": ({"fr": "Depuis quand avez-vous ce problème ?", "ar": "منذ متى لديك هذا المشكل؟", "en": "How long have you had this problem?"},
              {"fr": {"today": "Aujourd'hui", "days": "Quelques jours", "weeks": "Plus longtemps"},
               "ar": {"today": "اليوم", "days": "بضعة أيام", "weeks": "مدة أطول"},
               "en": {"today": "Today", "days": "A few days", "weeks": "Longer"}}),
    "gas_smell": ({"fr": "Sentez-vous une odeur de gaz ?", "ar": "هل تشم رائحة غاز؟", "en": "Can you smell gas?"}, _YES_NO),
    "burn_marks": ({"fr": "Voyez-vous des traces de brûlé, des étincelles ou une odeur de brûlé ?",
                    "ar": "هل ترى آثار احتراق أو شرارات أو تشم رائحة احتراق؟",
                    "en": "Do you see burn marks or sparks, or smell burning?"}, _YES_NO),
    "cracks": ({"fr": "Une fissure s'agrandit-elle ou un élément s'affaisse-t-il ?", "ar": "هل يتسع شق أو يهبط جزء من البناء؟",
                "en": "Is a crack getting bigger, or is something sagging?"}, _YES_NO),
    "water_running": ({"fr": "L'eau coule-t-elle en continu ?", "ar": "هل يسيل الماء باستمرار؟", "en": "Is the water running continuously?"}, _YES_NO),
    "valve_closed": ({"fr": "Avez-vous pu couper l'arrivée d'eau ?", "ar": "هل استطعت قطع وصول الماء؟", "en": "Could you shut off the water supply?"}, _YES_NO_UNKNOWN),
    "power_out": ({"fr": "Une partie du logement est-elle sans courant ?", "ar": "هل جزء من المسكن بلا كهرباء؟", "en": "Is part of the home without power?"}, _YES_NO),
    "ac_issue": ({"fr": "Que se passe-t-il ?", "ar": "ما المشكل؟", "en": "What is happening?"},
                 {"fr": {"no_cold": "Ne refroidit plus", "leak": "Fuit de l'eau", "noise": "Fait du bruit", "no_start": "Ne démarre pas"},
                  "ar": {"no_cold": "لا يبرّد", "leak": "يسرّب الماء", "noise": "يصدر ضجيجًا", "no_start": "لا يشتغل"},
                  "en": {"no_cold": "No longer cools", "leak": "Leaks water", "noise": "Makes noise", "no_start": "Won't start"}}),
    "appliance": ({"fr": "Quel appareil ?", "ar": "أي جهاز؟", "en": "Which appliance?"},
                  {"fr": {"washer": "Lave-linge / lave-vaisselle", "fridge": "Réfrigérateur / congélateur", "cooker": "Cuisinière / four", "water_heater": "Chauffe-eau", "other": "Autre"},
                   "ar": {"washer": "غسالة الملابس / الأواني", "fridge": "ثلاجة / مجمّد", "cooker": "طباخة / فرن", "water_heater": "سخان الماء", "other": "آخر"},
                   "en": {"washer": "Washing machine / dishwasher", "fridge": "Fridge / freezer", "cooker": "Cooker / oven", "water_heater": "Water heater", "other": "Other"}}),
    "locked_out": ({"fr": "Êtes-vous bloqué dehors en ce moment ?", "ar": "هل أنت عالق خارج المنزل الآن؟", "en": "Are you locked out right now?"}, _YES_NO),
    "humidity": ({"fr": "Y a-t-il de l'humidité ou des moisissures ?", "ar": "هل توجد رطوبة أو عفن؟", "en": "Is there damp or mould?"}, _YES_NO),
    "surface": ({"fr": "Surface approximative concernée", "ar": "المساحة المعنية تقريبًا", "en": "Approximate area concerned"},
                {"fr": {"s": "Moins de 5 m²", "m": "5 à 20 m²", "l": "Plus de 20 m²"}, "ar": {"s": "أقل من 5 م²", "m": "من 5 إلى 20 م²", "l": "أكثر من 20 م²"},
                 "en": {"s": "Under 5 m²", "m": "5 to 20 m²", "l": "Over 20 m²"}}),
    "wood_item": ({"fr": "Qu'est-ce qui est abîmé ?", "ar": "ما الذي تضرر؟", "en": "What is damaged?"},
                  {"fr": {"door": "Porte", "window": "Fenêtre / volet", "furniture": "Meuble / placard", "other": "Autre"},
                   "ar": {"door": "باب", "window": "نافذة / شباك", "furniture": "أثاث / خزانة", "other": "آخر"},
                   "en": {"door": "Door", "window": "Window / shutter", "furniture": "Furniture / cupboard", "other": "Other"}}),
    "metal_item": ({"fr": "Qu'est-ce qui est concerné ?", "ar": "ما المعني؟", "en": "What is concerned?"},
                   {"fr": {"gate": "Portail / porte", "railing": "Rampe / garde-corps", "grille": "Grille de fenêtre", "other": "Autre"},
                    "ar": {"gate": "بوابة / باب", "railing": "درابزين", "grille": "شبكة نافذة", "other": "آخر"},
                    "en": {"gate": "Gate / door", "railing": "Railing", "grille": "Window grille", "other": "Other"}}),
    "garden_job": ({"fr": "Quel travail ?", "ar": "ما العمل المطلوب؟", "en": "What kind of work?"},
                   {"fr": {"trim": "Taille / haie", "lawn": "Pelouse", "tree": "Arbre", "other": "Autre"},
                    "ar": {"trim": "تقليم / سياج", "lawn": "عشب", "tree": "شجرة", "other": "آخر"},
                    "en": {"trim": "Trimming / hedge", "lawn": "Lawn", "tree": "Tree", "other": "Other"}}),
    "place_type": ({"fr": "Quel type de lieu ?", "ar": "ما نوع المكان؟", "en": "What kind of place?"},
                   {"fr": {"apartment": "Appartement", "house": "Maison", "office": "Bureau / local"},
                    "ar": {"apartment": "شقة", "house": "منزل", "office": "مكتب / محل"},
                    "en": {"apartment": "Apartment", "house": "House", "office": "Office / shop"}}),
    "network_job": ({"fr": "Quel besoin ?", "ar": "ما الحاجة؟", "en": "What do you need?"},
                    {"fr": {"internet": "Internet / Wi-Fi", "cameras": "Caméras", "other": "Autre"},
                     "ar": {"internet": "إنترنت / واي فاي", "cameras": "كاميرات", "other": "آخر"},
                     "en": {"internet": "Internet / Wi-Fi", "cameras": "Cameras", "other": "Other"}}),
    "device_issue": ({"fr": "Quel est le problème ?", "ar": "ما المشكل؟", "en": "What is the problem?"},
                     {"fr": {"screen": "Écran cassé", "battery": "Batterie", "water": "Tombé dans l'eau", "no_start": "Ne s'allume plus", "other": "Autre"},
                      "ar": {"screen": "شاشة مكسورة", "battery": "البطارية", "water": "سقط في الماء", "no_start": "لا يشتغل", "other": "آخر"},
                      "en": {"screen": "Broken screen", "battery": "Battery", "water": "Dropped in water", "no_start": "Won't turn on", "other": "Other"}}),
    "can_drive": ({"fr": "Le véhicule peut-il rouler ?", "ar": "هل يمكن للمركبة أن تسير؟", "en": "Can the vehicle be driven?"}, _YES_NO),
}

# Questions per trade (the "since" question is always added last).
TRADE_QUESTIONS = {
    "plumber": ["water_running", "valve_closed", "gas_smell"],
    "electrician": ["burn_marks", "power_out"],
    "air_conditioning": ["ac_issue", "burn_marks"],
    "appliance_repair": ["appliance", "gas_smell", "burn_marks"],
    "locksmith": ["locked_out"],
    "carpenter": ["wood_item"],
    "mason": ["cracks", "surface"],
    "painter": ["humidity", "surface"],
    "tiler": ["surface", "cracks"],
    "welder": ["metal_item"],
    "gardening": ["garden_job"],
    "cleaning": ["place_type", "surface"],
    "network_installer": ["network_job"],
    "computer_repair": ["device_issue"],
    "phone_repair": ["device_issue"],
    "car_mechanic": ["can_drive"],
    "bodywork": ["can_drive"],
    "moto_repair": ["can_drive"],
}

# Answers that make the job urgent (same day), without being a safety danger.
URGENT_ANSWERS = {("water_running", "yes"), ("locked_out", "yes"), ("power_out", "yes")}

TEXTS = {
    "fr": {
        "safety_urgent": "Situation potentiellement dangereuse. Éloignez-vous si nécessaire et contactez les services compétents "
                         "(Protection civile 14, Sonelgaz / gaz et électricité 3303). N'essayez pas de réparer vous-même.",
        "safety_caution": {"flood": "Prudence : coupez l'eau et l'électricité de la zone si vous pouvez le faire sans risque, et ne touchez pas aux appareils mouillés.",
                           "gas_appliance": "Appareil au gaz : n'intervenez pas vous-même. Si une odeur de gaz apparaît, fermez le robinet, aérez, n'allumez rien et appelez les secours.",
                           "electric": "La photo évoque un risque électrique : ne touchez ni les fils ni la prise, coupez le disjoncteur si vous pouvez le faire sans risque.",
                           "structure": "La photo évoque un dommage du gros œuvre : éloignez-vous de la zone si elle s'aggrave et faites vérifier rapidement."},
        "reason": {"gas": "odeur ou fuite de gaz", "fire": "fumée, feu ou brûlure", "electric": "risque électrique",
                   "structure": "risque structurel", "water_electric": "eau près de l'électricité", "flood": "dégât des eaux", "gas_appliance": "appareil au gaz"},
        "summary_found": "Indices relevés dans votre description : {hints}. Métier probable : {trade} (à confirmer).",
        "summary_weak": "Peu d'indices dans votre description. Choisissez le métier ou précisez votre problème.",
        "summary_none": "Analyse non concluante : choisissez le métier ou précisez votre problème.",
        "summary_photo": "La photo évoque : {problems}. Métier probable : {trade} (à confirmer).",
        "summary_photo_text": "La photo évoque : {problems}. Votre description cite : {hints}. Métier probable : {trade} (à confirmer).",
        "summary_photo_conflict": "La photo évoque : {problems}, mais votre description oriente vers un autre métier. Choisissez le métier qui correspond.",
        "quality_dark": "Photo sombre : reprenez-la avec plus de lumière si possible.",
        "quality_blurry": "Photo floue : tenez le téléphone immobile et rapprochez-vous.",
        "quality_small": "Photo de petite taille : les détails risquent d'être peu visibles.",
        "request_photo": "[Photo jointe – dossier VISION]",
        "answers_title": "Précisions",
    },
    "en": {
        "safety_urgent": "Potentially dangerous situation. Move away if needed and contact the emergency services "
                         "(Civil Protection 14, Sonelgaz gas & electricity 3303). Do not try to repair it yourself.",
        "safety_caution": {"flood": "Be careful: turn off the water and electricity in the area if you can do it safely, and do not touch wet appliances.",
                           "gas_appliance": "Gas appliance: do not work on it yourself. If you smell gas, close the valve, air the room, switch nothing on and call the emergency services.",
                           "electric": "The photo suggests an electrical hazard: do not touch the wires or the socket, switch off the breaker if you can do it safely.",
                           "structure": "The photo suggests damage to the structure: keep away from the area if it gets worse and have it checked quickly."},
        "reason": {"gas": "gas smell or leak", "fire": "smoke, fire or burning", "electric": "electrical hazard",
                   "structure": "structural risk", "water_electric": "water near electricity", "flood": "water damage", "gas_appliance": "gas appliance"},
        "summary_found": "Clues found in your description: {hints}. Likely trade: {trade} (to be confirmed).",
        "summary_weak": "Few clues in your description. Choose the trade or describe the problem in more detail.",
        "summary_none": "Analysis not conclusive: choose the trade or describe the problem in more detail.",
        "summary_photo": "The photo suggests: {problems}. Likely trade: {trade} (to be confirmed).",
        "summary_photo_text": "The photo suggests: {problems}. Your description mentions: {hints}. Likely trade: {trade} (to be confirmed).",
        "summary_photo_conflict": "The photo suggests: {problems}, but your description points to another trade. Choose the trade that fits.",
        "quality_dark": "Dark photo: take it again with more light if possible.",
        "quality_blurry": "Blurry photo: hold the phone still and move closer.",
        "quality_small": "Small photo: details may be hard to see.",
        "request_photo": "[Photo attached – VISION case]",
        "answers_title": "Details",
    },
    "ar": {
        "safety_urgent": "وضع قد يكون خطيرًا. ابتعد إن لزم الأمر واتصل بالمصالح المختصة "
                         "(الحماية المدنية 14، سونلغاز للغاز والكهرباء 3303). لا تحاول الإصلاح بنفسك.",
        "safety_caution": {"flood": "احذر: اقطع الماء والكهرباء عن المكان إن أمكن دون خطر، ولا تلمس الأجهزة المبللة.",
                           "gas_appliance": "جهاز يعمل بالغاز: لا تتدخل بنفسك. إذا شممت رائحة غاز، أغلق الصنبور، هوِّ المكان، لا تشعل شيئًا واتصل بالنجدة.",
                           "electric": "تشير الصورة إلى خطر كهربائي: لا تلمس الأسلاك ولا المقبس، واقطع القاطع الكهربائي إن أمكن دون خطر.",
                           "structure": "تشير الصورة إلى ضرر في البناء: ابتعد عن المكان إذا تفاقم واطلب فحصه بسرعة."},
        "reason": {"gas": "رائحة أو تسرب غاز", "fire": "دخان أو حريق أو احتراق", "electric": "خطر كهربائي",
                   "structure": "خطر على البناء", "water_electric": "ماء قرب الكهرباء", "flood": "أضرار المياه", "gas_appliance": "جهاز يعمل بالغاز"},
        "summary_found": "مؤشرات في وصفك: {hints}. الحرفة المرجحة: {trade} (يجب التأكيد).",
        "summary_weak": "مؤشرات قليلة في وصفك. اختر الحرفة أو وضّح مشكلتك.",
        "summary_none": "التحليل غير حاسم: اختر الحرفة أو وضّح مشكلتك.",
        "summary_photo": "تشير الصورة إلى: {problems}. الحرفة المرجحة: {trade} (يجب التأكيد).",
        "summary_photo_text": "تشير الصورة إلى: {problems}. يذكر وصفك: {hints}. الحرفة المرجحة: {trade} (يجب التأكيد).",
        "summary_photo_conflict": "تشير الصورة إلى: {problems}، لكن وصفك يوجه نحو حرفة أخرى. اختر الحرفة المناسبة.",
        "quality_dark": "الصورة مظلمة: أعد التقاطها بإضاءة أكبر إن أمكن.",
        "quality_blurry": "الصورة غير واضحة: ثبّت الهاتف واقترب أكثر.",
        "quality_small": "الصورة صغيرة: قد لا تظهر التفاصيل جيدًا.",
        "request_photo": "[صورة مرفقة – ملف VISION]",
        "answers_title": "توضيحات",
    },
}


def lang_of(lang: str | None) -> str:
    return lang if lang in TEXTS else "fr"


def questions_for(trade: str | None, lang: str | None) -> list[dict]:
    lg = lang_of(lang)
    ids = (TRADE_QUESTIONS.get(trade or "", []) + ["since"]) if trade else ["since"]
    out = []
    for qid in ids:
        texts, options = QUESTIONS[qid]
        out.append({"id": qid, "text": texts[lg], "type": "single",
                    "options": [{"id": k, "label": v} for k, v in options[lg].items()]})
    return out


def valid_answer(qid: str, value: str) -> bool:
    return qid in QUESTIONS and value in QUESTIONS[qid][1]["fr"]
