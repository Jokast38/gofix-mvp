"""Public datasets used to bootstrap VISION V2.

kind:
  mendeley  - Mendeley Data; the licence is read from its public API.
  roboflow  - Roboflow Universe; needs a free API key in ROBOFLOW_API_KEY. The licence is read from the
              API or from the README of the export. version None = latest.
  local     - a folder on disk, one sub-folder per class (e.g. photos taken by partner pros, with the
              client's consent). licence must be filled in by hand.

labels: source class -> GoFix problem from taxonomy.PROBLEMS, or None to skip it on purpose.
Class names are compared normalised (lowercase, anything else than a-z0-9 -> "_").
A class missing from `labels` is NOT guessed: its images are skipped and listed in the report,
so a person decides the mapping. Roboflow class lists can change between versions: check the report.

max_per_label caps what one source can bring to one label, so one big source does not drown the others.
"""

# Mappings decided after looking at `prepare.py preview` (2026-12-01). Every class is listed: None = seen and refused.
REVIEWED = {
    # The same burnt power strip on a gingham tablecloth again (same authors as house_wall_damage); "open copper" is
    # computer power-supply wiring; "overloaded socket" is not a repair problem. Damaged cables lying around: kept.
    "hazard_detector": {"burned_socket": None, "overloaded_socket": None, "damage_wire": "exposed_wiring",
                        "open_copper": None, "-": None},
    "physical_electrical_hazard": {"burned_socket": None, "overloaded_socket": None, "damage_wire": "exposed_wiring"},
    # Real installations with wires hanging out of boxes. "No Hazard" = building sites, not homes.
    "hazard_loose_wires": {"loose_wires": "exposed_wiring", "fire": None, "smoke": None, "no_hazard": None, "hole": None},
    # Shutterstock / Getty / Alamy watermarks: stock photos re-uploaded under CC BY, the uploader cannot license them.
    "damaged_socket": {"damaged_socket": None},
    "outlets_fires": {"safe_outlet": None, "overloaded_outlet": None, "fire": None},
    # Indoor ceilings and walls, phone photos: the best match for GoFix. Labels are a bit loose (mould in "crack").
    "ceiling_defects": {"ceiling_damp": "dampness", "ceiling_stain": "dampness", "ceiling_mold": "mold",
                        "ceiling_crack": "wall_crack", "ceiling_hole": None},
    # Facade streaks on concrete: exterior but real dampness.
    "water_stains": {"water_stain": "dampness", "paint_peeling": "peeling_paint", "crack": "wall_crack", "corrosion": None},
    # Burst pipes, sinks, traps. Some frames carry a website name: lower legal certainty, capped.
    "home_maintenance": {"leak": "water_leak", "water_leak": "water_leak"},
    "water_damage": {"water_damage_detection": None},   # street floods with stock watermarks
    "leaking": {"leaking": None},                         # bridge inspection photos
    "leaks_dataset": {"fuga": None},                      # industrial water AND gas leaks, stock watermarks
    # Indoor split units, many Roboflow mosaics. Shows an installation, not a fault.
    "air_conditioner": {"air_conditioner": "ac_unit"},
    "efflorescence_det": {"efflorescence": "efflorescence"},
    # Bridge and parking structures: only exposed rebar / spalling are useful.
    "wall_damage_lulu": {"rebar": "spalling", "spall": "spalling", "spallingw": "spalling", "crack": None,
                         "efflorescence": None, "rust": None, "scaling": None},
}
CAPS = {"home_maintenance": 400, "air_conditioner": 300, "wall_damage_lulu": 300, "water_stains": 250}

SOURCES = [
    {
        "key": "mendeley_concrete_crack",
        "kind": "mendeley",
        "dataset_id": "5y9wdsg2zt",
        "title": "Concrete Crack Images for Classification",
        "url": "https://data.mendeley.com/datasets/5y9wdsg2zt",
        # 227x227 close-ups of concrete from METU campus buildings (20 000 per class)
        "labels": {"positive": "wall_crack", "negative": "no_visible_problem"},
        "max_per_label": 1500,
    },
    {
        "key": "rf_building_defect",
        "kind": "roboflow",
        "workspace": "builddef2",
        "project": "building-defect-mmjsi",
        "version": None,
        "title": "Building defect",
        "url": "https://universe.roboflow.com/builddef2/building-defect-mmjsi",
        "labels": {"crack": "wall_crack", "stairstep_crack": "structural_crack", "mold": "mold",
                   "peeling_paint": "peeling_paint", "water_seepage": "dampness"},
    },
    {
        "key": "rf_wall_dataset",
        "kind": "roboflow",
        "workspace": "final-year-project-dgunq",
        "project": "wall-dataset-training",
        "version": None,
        "title": "Wall Dataset Training",
        "url": "https://universe.roboflow.com/final-year-project-dgunq/wall-dataset-training",
        "labels": {"crack": "wall_crack", "cracks": "wall_crack", "mold": "mold", "mould": "mold",
                   "paint_defect": "peeling_paint", "water_stain": "dampness"},
    },
    {
        "key": "rf_house_wall_damage",
        "kind": "roboflow",
        "workspace": "salehs",
        "project": "house-wall-damage",
        "version": None,
        "title": "House-Wall-Damage",
        "url": "https://universe.roboflow.com/salehs/house-wall-damage",
        # "electrical_fault" (checked 2026-12-01): mostly ONE burnt power strip on the same gingham tablecloth, photographed
        # from many angles, plus loose wires. A model would learn "tablecloth = fault": left out on purpose.
        "labels": {"wall_crack": "wall_crack", "peeling": "peeling_paint", "spalling": "spalling",
                   "algae": "mold", "electrical_fault": None},
    },
    {
        "key": "rf_mold_detection",  # no exportable version on Roboflow (2026-12-01)
        "kind": "roboflow",
        "workspace": "aravdash",
        "project": "mold-detection-jykli",
        "version": None,
        "title": "mold detection",
        "url": "https://universe.roboflow.com/aravdash/mold-detection-jykli",
        "labels": {"mold": "mold", "unlabeled": None},
    },
    {
        "key": "rf_water_leak",
        "kind": "roboflow",
        "workspace": "school-yfphj",
        "project": "water-leak",
        "version": None,
        "title": "Water Leak",
        "url": "https://universe.roboflow.com/school-yfphj/water-leak",
        # Only class "Water" (checked 2026-12-01): grey thermal-camera images of ceilings, nothing like a phone photo
        "labels": {"water": None},
    },
    {
        "key": "rf_leaked_water",  # no exportable version on Roboflow (2026-12-01)
        "kind": "roboflow",
        "workspace": "question-4gspe",
        "project": "leaked-water",
        "version": None,
        "title": "leaked water",
        "url": "https://universe.roboflow.com/question-4gspe/leaked-water",
        "labels": {"leak": "water_leak", "leaked_water": "water_leak", "water": "water_leak", "water_leak": "water_leak"},
    },
    {
        "key": "rf_water_leakage_detection",
        "kind": "roboflow",
        "workspace": "ml-team-wqe1t",
        "project": "water_leakage_detection",
        "version": None,
        "title": "water_leakage_detection",
        "url": "https://universe.roboflow.com/ml-team-wqe1t/water_leakage_detection",
        "labels": {"leak": "water_leak", "leakage": "water_leak", "water_leak": "water_leak", "water_leakage": "water_leak"},
    },
    {
        "key": "rf_water_pipe_defect",
        "kind": "roboflow",
        "workspace": "gnuhydrosystemlab",
        "project": "water-pipe-defect-7wrw3",
        "version": None,
        "title": "Water pipe defect",
        "url": "https://universe.roboflow.com/gnuhydrosystemlab/water-pipe-defect-7wrw3",
        # Classes "0" crack, "1" exfoliation, "2" scale (checked 2026-12-01): concrete close-ups (already plenty from
        # Mendeley) and inspection-camera views inside pipes, which a client never takes. Left out on purpose.
        "labels": {"0": None, "1": None, "2": None},
    },
    # Candidates found 2026-12-01 for the empty problems. labels are empty on purpose: nothing enters the dataset
    # until someone has looked at `python prepare.py preview` and filled the mapping.
    *[{"key": f"rf_{key}", "kind": "roboflow", "workspace": ws, "project": proj, "version": None, "title": title,
       "url": f"https://universe.roboflow.com/{ws}/{proj}", "labels": REVIEWED.get(key, {}), "max_per_label": CAPS.get(key, 500),
       "candidate": key not in REVIEWED}
      for key, ws, proj, title in [
          # electricity
          ("hazard_detector", "hazard-detector", "hazarddetector", "HazardDetector"),
          ("damaged_socket", "hehe-oqesf", "damaged-socket-o3bs3", "damaged-socket"),
          ("home_safety_hazards", "safety-hazard-detecting-in-home-settings", "detecting-safety-hazards", "Detecting safety hazards"),
          ("quakesafe", "meralco", "quakesafe-2-0", "quakesafe 2.0"),
          ("physical_electrical_hazard", "physical-electrical-hazard", "physical-electrical-hazard", "physical electrical hazard"),
          ("outlets_fires", "detecting-safety-of-electrical-outlets-and-electrical-fires", "infocomm-project-2kqie", "Infocomm project"),
          ("hazard_loose_wires", "proj-0nmnn", "hazard_detection-hjsuv", "Hazard_Detection"),
          # water damage, ceilings, indoor defects
          ("ceiling_defects", "scipublic", "ceiling-y9dkm", "Ceiling"),
          ("water_stains", "yungtedllsys-workspace", "auto-labelling-for-water-stains", "Auto Labelling for Water Stains"),
          ("home_maintenance", "my-workspace-idasb", "home-maintenance-nyn2f", "home maintenance"),
          ("indoor_apartment_defects", "cuhk-ldjub", "indoor_apartment_defects", "indoor_apartment_defects"),
          ("water_damage", "bhardwajs-workspace", "water-damage-detection", "Water damage detection"),
          ("leaking", "nattahnuch", "leaking", "Leaking"),
          ("leaks_dataset", "proyectoleaksdatos", "leaks_dataset", "Leaks_Dataset"),
          # air conditioning
          ("air_conditioner", "coder-ih4zv", "air_conditioner", "Air_Conditioner"),
          # masonry, tiles
          ("efflorescence_det", "building-fault-detection-and-diagnostics", "efflorescence-det", "Efflorescence-Det"),
          ("wall_damage_lulu", "lulu-atjgh", "damage_dataset-n1agm-kijhl", "Damage_dataset"),
          ("tile_mold_defects", "joe-i4soa", "building-defect", "building defect (tiles)"),
          ("tile_damage", "spencerworkspace", "all-tile-image-dataset-v1-feph5", "ALL tile image dataset v1"),
          # rust
          ("pipe_rust", "project-0lajs", "pipe_rust-nywax", "pipe_rust"),
          ("rust_door", "cdd", "severe_rust_corrosion_door_zoom_out_2", "severe_rust_corrosion_door_zoom_out_2"),
          ("rust_materials", "prova-07nt4", "rustmaterials-l2wad", "Rustmaterials"),
      ]],
    # Example for photos collected by GoFix itself (keep commented until the folder exists):
    # {
    #     "key": "gofix_partner_pros_2027_01",
    #     "kind": "local",
    #     "path": "C:/chemin/vers/photos-pros",      # one sub-folder per problem id
    #     "title": "Photos d'interventions des pros partenaires",
    #     "url": "",
    #     "licence": "GoFix (consentement client)",
    #     "labels": {"water_leak": "water_leak", "burnt_outlet": "burnt_outlet"},
    # },
]

# Licences that allow commercial training. Share-alike (SA) is left out on purpose: whether a trained model
# is a derivative work is unsettled, ask a lawyer before adding it. NC (non-commercial) and ND never qualify.
ALLOWED_LICENCES = {
    "cc by 4.0": "CC BY 4.0", "cc by 3.0": "CC BY 3.0", "cc by 2.0": "CC BY 2.0",
    "cc0": "CC0 1.0", "cc0 1.0": "CC0 1.0", "public domain": "Public Domain",
    "mit": "MIT", "apache 2.0": "Apache 2.0",
}
