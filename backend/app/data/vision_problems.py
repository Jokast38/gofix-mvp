"""GoFix VISION problem list: the labels an expert can tick and the image model predicts (multi-label).

DRAFT awaiting validation by GoFix. Single source of truth: the training tools (ml/vision) load this file.
Each problem belongs to one trade of vision_rules.TRADES so a prediction can still feed AI MATCH.
`safety` names a SAFETY_RULES reason: a photo showing it raises at least a "caution" banner (never "urgent"
from the photo alone: a false alarm sending people to call 14 is not acceptable).
Vehicles, IT and phones are out of scope (photos of a screen or an engine say little).
"""

PROBLEMS = {
    # Plumbing
    "water_leak":        {"trade": "plumber", "fr": "Fuite d'eau visible", "en": "Visible water leak", "ar": "تسرب مياه ظاهر"},
    "pipe_corrosion":    {"trade": "plumber", "fr": "Tuyau rouillé ou corrodé", "en": "Rusted or corroded pipe", "ar": "أنبوب صدئ أو متآكل"},
    "clogged_drain":     {"trade": "plumber", "fr": "Évier, lavabo ou WC bouché", "en": "Clogged sink, basin or toilet", "ar": "مغسلة أو مرحاض مسدود"},
    "faucet_damaged":    {"trade": "plumber", "fr": "Robinet cassé ou qui goutte", "en": "Broken or dripping tap", "ar": "حنفية مكسورة أو تقطر"},
    "water_heater":      {"trade": "plumber", "fr": "Chauffe-eau ou chaudière", "en": "Water heater or boiler", "ar": "سخان ماء أو مرجل", "safety": "gas_appliance"},
    # Building
    "wall_crack":        {"trade": "mason", "fr": "Fissure dans un mur", "en": "Wall crack", "ar": "شق في الحائط"},
    "structural_crack":  {"trade": "mason", "fr": "Fissure importante (escalier, plafond, poutre)", "en": "Major crack (stair-step, ceiling, beam)", "ar": "شق كبير (درج، سقف، عارضة)", "safety": "structure"},
    "spalling":          {"trade": "mason", "fr": "Béton éclaté, fer apparent", "en": "Spalled concrete, exposed rebar", "ar": "خرسانة متشققة وحديد ظاهر", "safety": "structure"},
    "dampness":          {"trade": "mason", "fr": "Humidité, infiltration, tache d'eau", "en": "Damp, seepage, water stain", "ar": "رطوبة أو تسرب أو بقعة ماء"},
    "mold":              {"trade": "painter", "fr": "Moisissure", "en": "Mould", "ar": "عفن"},
    "peeling_paint":     {"trade": "painter", "fr": "Peinture qui cloque ou s'écaille", "en": "Blistering or peeling paint", "ar": "طلاء منتفخ أو متقشر"},
    "efflorescence":     {"trade": "mason", "fr": "Salpêtre (dépôt blanc)", "en": "Efflorescence (white deposit)", "ar": "أملاح بيضاء على الحائط"},
    "broken_tile":       {"trade": "tiler", "fr": "Carrelage cassé ou décollé", "en": "Broken or loose tile", "ar": "بلاط مكسور أو مقلوع"},
    # Electricity
    "burnt_outlet":      {"trade": "electrician", "fr": "Prise ou interrupteur brûlé", "en": "Burnt socket or switch", "ar": "بريز أو مفتاح محروق", "safety": "electric"},
    "exposed_wiring":    {"trade": "electrician", "fr": "Fils dénudés ou apparents", "en": "Bare or exposed wires", "ar": "أسلاك عارية أو ظاهرة", "safety": "electric"},
    "electrical_panel":  {"trade": "electrician", "fr": "Tableau électrique, disjoncteur", "en": "Electrical panel, breaker", "ar": "لوحة كهربائية أو قاطع"},
    "socket_damaged":    {"trade": "electrician", "fr": "Prise ou interrupteur cassé", "en": "Broken socket or switch", "ar": "بريز أو مفتاح مكسور"},
    "light_fixture":     {"trade": "electrician", "fr": "Luminaire, plafonnier", "en": "Light fitting", "ar": "إنارة أو ثريا"},
    # Air conditioning and appliances
    "ac_water_leak":     {"trade": "air_conditioning", "fr": "Climatiseur qui fuit", "en": "Leaking air conditioner", "ar": "مكيف يقطر ماء"},
    "ac_unit":           {"trade": "air_conditioning", "fr": "Unité de climatisation (intérieure ou extérieure)", "en": "Air-conditioning unit (indoor or outdoor)", "ar": "وحدة مكيف (داخلية أو خارجية)"},
    "appliance_fault":   {"trade": "appliance_repair", "fr": "Électroménager en panne", "en": "Faulty appliance", "ar": "جهاز كهرومنزلي معطل"},
    "gas_cooker":        {"trade": "appliance_repair", "fr": "Cuisinière ou plaque à gaz", "en": "Gas cooker or hob", "ar": "طباخة بالغاز", "safety": "gas_appliance"},
    # Doors, windows, metal
    "broken_lock":       {"trade": "locksmith", "fr": "Serrure ou cylindre cassé", "en": "Broken lock or cylinder", "ar": "قفل مكسور"},
    "damaged_door":      {"trade": "carpenter", "fr": "Porte abîmée ou qui ferme mal", "en": "Damaged or misaligned door", "ar": "باب متضرر أو لا يغلق"},
    "damaged_window":    {"trade": "carpenter", "fr": "Fenêtre ou volet abîmé", "en": "Damaged window or shutter", "ar": "نافذة أو شباك متضرر"},
    "rusted_metal":      {"trade": "welder", "fr": "Portail, grille ou rampe rouillé ou cassé", "en": "Rusted or broken gate, grille or railing", "ar": "باب حديدي أو شبكة أو درابزين صدئ"},
    # Negatives: needed so the model can say "nothing visible" instead of forcing a problem
    "no_visible_problem": {"trade": None, "fr": "Aucun problème visible", "en": "No visible problem", "ar": "لا يوجد مشكل ظاهر"},
}
