"""
Passerelle V2 du projet 15.

Elle joue deux acteurs du workflow OLGA :
  - le robot (simulé) : il récupère les missions lancées et renvoie un rapport de ronde ;
  - l'agent IA : il lit le rapport et propose un niveau d'alerte, un résumé et une action.

Elle passe uniquement par l'API OLGA (instances / submit-step), comme le ferait
la vraie passerelle avec un robot Unitree en V3.
"""
import base64
import io
import json
import logging
import os
import random
import threading
import time
from datetime import datetime

import requests
from PIL import Image, ImageDraw

API = os.environ.get("OLGA_API", "http://api:9091").rstrip("/")
OLLAMA = os.environ.get("OLLAMA_URL", "http://ollama:11434").rstrip("/")
MODEL = os.environ.get("IA_MODEL", "qwen2.5:1.5b")
ROBOT = os.environ.get("ROBOT_EMAIL", "robot.simule@projet15.local")
AGENT = os.environ.get("AGENT_EMAIL", "agent.ia@projet15.local")
SUPERVISEURS = [e.strip() for e in os.environ.get("SUPERVISEURS", "test@olga.com").split(",") if e.strip()]
POLL = int(os.environ.get("POLL_SECONDS", "5"))
ROBOT_DELAY = int(os.environ.get("ROBOT_DELAY", "10"))
P_ANOMALIE = float(os.environ.get("P_ANOMALIE", "0.4"))

# Inventaires créés au premier démarrage (un par workflow).
INVENTAIRES = {
    "P15-RONDE": {"workflow": "ronde_inspection", "groupes": ["Superviseur", "Robot", "Agent IA"]},
    "P15-FLEUR": {"workflow": "robot_fleur", "groupes": ["Superviseur", "Robot"]},
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("passerelle")

# Zones du site : température normale et température en cas d'anomalie.
ZONES = {
    "Hall A": (18, 25, 34, 42),
    "Hall B": (18, 25, 34, 42),
    "Stockage": (14, 21, 29, 36),
    "Compresseurs": (45, 60, 72, 88),
    "Zone ATEX": (17, 24, 31, 39),
    "Quai 2": (8, 19, 28, 34),
}
ANOMALIES = [
    "fuite d'huile au sol, flaque d'environ 30 cm",
    "bruit métallique anormal et vibrations",
    "porte coupe-feu restée ouverte",
    "odeur de brûlé près de l'armoire électrique",
    "voyant rouge allumé sur le tableau de commande",
    "flaque d'eau à côté d'un câble au sol",
    "palette qui bloque l'allée de circulation",
    "chaleur anormale au toucher sur le carter",
]


# ---------------------------------------------------------------- API OLGA
def api_get(path):
    r = requests.get(f"{API}{path}", timeout=30)
    r.raise_for_status()
    return r.json()


def api_post(path, body):
    r = requests.post(f"{API}{path}", json=body, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"{path} -> {r.status_code} {r.text[:300]}")
    try:
        j = r.json()
    except ValueError:
        return r.text
    if isinstance(j, dict) and (j.get("Error") or j.get("error")):
        raise RuntimeError(f"{path} -> {j.get('Error') or j.get('error')}")
    return j


def wait_api():
    while True:
        try:
            api_get("/getWorkflowsMin")
            return
        except Exception:
            log.info("En attente de l'API OLGA...")
            time.sleep(5)


def bootstrap():
    """Prépare OLGA une seule fois : groupes sur les étapes et inventaires."""
    # 1) Chaque étape est réservée à son acteur (form_groups = form_actors).
    for code, inv in INVENTAIRES.items():
        try:
            wf = api_get(f"/getWorkflowById_v2/{inv['workflow']}")
            wf = wf.get("workflow", wf)
            changed = False
            for node in wf.get("nodes", []):
                d = node.get("data", {})
                if d.get("type") == "form" and d.get("form_actors") and not d.get("form_groups"):
                    d["form_groups"] = list(d["form_actors"])
                    changed = True
            if changed:
                api_post("/saveWorkflow", wf)
                log.info("Workflow %s : chaque étape est réservée à son acteur", inv["workflow"])
        except Exception as e:
            log.warning("Workflow %s non préparé : %s", inv["workflow"], e)

    # 2) Un inventaire par workflow, avec les membres de chaque groupe.
    try:
        existants = {i.get("code") for i in api_get("/getAllInventories") if isinstance(i, dict)}
    except Exception:
        existants = set()
    for code, inv in INVENTAIRES.items():
        if code in existants:
            continue
        membres = {"Superviseur": SUPERVISEURS, "Robot": [ROBOT], "Agent IA": [AGENT]}
        now = int(time.time() * 1000)
        body = {
            "code": code,
            "label": inv["workflow"],
            "workflows": [inv["workflow"]],
            "groupes": {g: membres[g] for g in inv["groupes"]},
            "sessions": [],
            "forms": [],
            "last_updated": now,
            "date_début": now,
            "date_fin": now + 10 * 365 * 24 * 3600 * 1000,
        }
        try:
            api_post("/saveInventory", body)
            log.info("Inventaire %s créé pour %s", code, inv["workflow"])
        except Exception as e:
            log.warning("Inventaire %s non créé : %s", code, e)


# ---------------------------------------------------------------- outils
def edit_fields(form):
    return [f for f in (form or {}).get("form", [])
            if f.get("field_key") and f.get("field_mode", "edit") != "view"
            and f.get("field_type") not in ("notice", "section")]


def options(field):
    return [o.get("label") for o in (field.get("field_options") or {}).get("options", []) if o.get("label")]


def photo_simulee(zone, anomalie):
    """Image de caméra simulée (320x240), renvoyée en data URL JPEG."""
    img = Image.new("RGB", (320, 240), (52, 58, 64))
    d = ImageDraw.Draw(img)
    for x in range(0, 320, 40):
        d.line([(x, 160), (160 + (x - 160) * 2, 240)], fill=(80, 86, 92))
    d.rectangle([20, 60, 120, 160], outline=(150, 160, 170), width=3)
    d.rectangle([180, 40, 300, 160], outline=(150, 160, 170), width=3)
    if anomalie:
        d.ellipse([150, 150, 230, 190], fill=(30, 30, 30), outline=(200, 60, 50), width=3)
        d.rectangle([4, 4, 316, 236], outline=(220, 50, 40), width=4)
    d.rectangle([0, 0, 320, 18], fill=(0, 0, 0))
    d.text((6, 3), f"CAM ROBOT-01  {zone[:18]}  {datetime.now():%H:%M:%S}", fill=(0, 255, 120))
    d.text((6, 222), "SIMULATION V2", fill=(255, 200, 0))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=60)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def photo_fleur(zone):
    """Photo simulée d'une fleur (démonstrateur) : l'espèce est tirée au hasard."""
    import math
    img = Image.new("RGB", (320, 240), (135, 185, 230))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 175, 320, 240], fill=(70, 135, 60))
    nom, couleur = random.choice([("tulipe", (215, 35, 60)), ("marguerite", (250, 250, 250)),
                                  ("tournesol", (250, 200, 30)), ("lavande", (150, 105, 205))])
    cx, cy = 160, 95
    d.line([(cx, cy), (cx, 205)], fill=(40, 110, 40), width=6)
    d.ellipse([cx + 4, 145, cx + 44, 165], fill=(50, 135, 50))
    if nom == "tulipe":
        d.ellipse([cx - 28, cy - 35, cx + 28, cy + 25], fill=couleur)
        d.polygon([(cx - 28, cy - 12), (cx - 15, cy - 52), (cx, cy - 22), (cx + 15, cy - 52), (cx + 28, cy - 12)], fill=couleur)
    elif nom == "lavande":
        for i in range(9):
            d.ellipse([cx - 8, cy - 62 + i * 9, cx + 8, cy - 48 + i * 9], fill=couleur)
    else:
        r = 30 if nom == "tournesol" else 26
        for a in range(0, 360, 30):
            px, py = cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))
            d.ellipse([px - 14, py - 14, px + 14, py + 14], fill=couleur, outline=(205, 205, 205) if nom == "marguerite" else None)
        d.ellipse([cx - 16, cy - 16, cx + 16, cy + 16], fill=(95, 60, 20) if nom == "tournesol" else (240, 200, 40))
    d.rectangle([0, 0, 320, 18], fill=(0, 0, 0))
    d.text((6, 3), f"CAM ROBOT-01  {zone[:18]}  {datetime.now():%H:%M:%S}", fill=(0, 255, 120))
    d.text((6, 222), "SIMULATION V2", fill=(255, 200, 0))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- robot simulé
def rapport_robot(form, data):
    zone = data.get("zone") or "Hall A"
    tmin, tmax, amin, amax = ZONES.get(zone, (18, 25, 34, 42))
    anomalie = random.random() < P_ANOMALIE
    temp = round(random.uniform(amin, amax) if anomalie else random.uniform(tmin, tmax), 1)
    points = data.get("points_controle") or "points habituels de la zone"
    if anomalie:
        obs = (f"Ronde terminée sur {zone}. Points contrôlés : {points}. "
               f"Anomalie repérée : {random.choice(ANOMALIES)}. Température relevée {temp} °C.")
    else:
        obs = (f"Ronde terminée sur {zone}. Points contrôlés : {points}. "
               f"Rien d'anormal : pas de fuite, pas de bruit inhabituel, température normale ({temp} °C).")

    out = {}
    for f in edit_fields(form):
        k, t = f["field_key"], f.get("field_type", "")
        if k == "temperature":
            out[k] = temp
        elif k == "observations":
            out[k] = obs
        elif k == "anomalie":
            opts = options(f) or ["Non", "Oui"]
            out[k] = next((o for o in opts if o.lower().startswith("oui" if anomalie else "non")), opts[0])
        elif t == "file":
            fleur = "consigne" in data or "fleur" in str(form.get("form_label", "")).lower()
            out[k] = photo_fleur(zone) if fleur else photo_simulee(zone, anomalie)
        elif k == "position":
            out[k] = f"{zone} : x = {random.uniform(2, 40):.1f} m, y = {random.uniform(1, 25):.1f} m"
        elif t == "select":
            out[k] = random.choice(options(f) or ["Simulé"])
        elif t == "input:number":
            out[k] = round(random.uniform(0, 100), 1)
        else:
            out[k] = "Valeur renvoyée par le robot simulé"
    out["rapport_source"] = "Robot simulé (passerelle V2)"
    out["rapport_heure"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    return out


# ---------------------------------------------------------------- agent IA
IA_PRETE = threading.Event()


def ensure_model():
    while True:
        try:
            tags = requests.get(f"{OLLAMA}/api/tags", timeout=10).json()
            if any(m.get("name", "").startswith(MODEL) for m in tags.get("models", [])):
                log.info("Modèle IA prêt : %s", MODEL)
                IA_PRETE.set()
                return True
            log.info("Téléchargement du modèle %s (quelques minutes la première fois)...", MODEL)
            requests.post(f"{OLLAMA}/api/pull", json={"model": MODEL, "stream": False}, timeout=1800)
        except Exception as e:
            log.info("En attente du serveur IA (%s)", e.__class__.__name__)
            time.sleep(10)


def regles_secours(data, niveaux):
    """Si l'IA ne répond pas : règles simples pour ne jamais bloquer la mission."""
    anomalie = str(data.get("anomalie", "")).lower().startswith("oui")
    try:
        temp = float(data.get("temperature"))
    except (TypeError, ValueError):
        temp = None
    zone = data.get("zone", "")
    tmax = ZONES.get(zone, (0, 25, 0, 0))[1]
    if anomalie and temp is not None and temp > tmax + 10:
        niveau = "Critique"
    elif anomalie or (temp is not None and temp > tmax):
        niveau = "À surveiller"
    else:
        niveau = "RAS"
    niveau = next((n for n in niveaux if n.lower() == niveau.lower()), niveaux[0])
    return {
        "niveau_alerte": niveau,
        "resume_analyse": f"Ronde sur {zone} : anomalie {'signalée' if anomalie else 'non signalée'}, température {temp} °C.",
        "action_proposee": "Envoyer un technicien vérifier la zone." if niveau != "RAS" else "Aucune action, prochaine ronde comme prévu.",
    }


def analyse_ia(form, data):
    champs = {f["field_key"]: f for f in edit_fields(form)}
    niveaux = options(champs.get("niveau_alerte", {})) or ["RAS", "À surveiller", "Critique"]
    rapport = {k: data.get(k) for k in ("zone", "robot", "points_controle", "temperature", "observations", "anomalie") if data.get(k) is not None}
    tmin, tmax = ZONES.get(data.get("zone", ""), (None, None, 0, 0))[:2]

    prompt = (
        "Tu es l'agent IA de supervision d'un site industriel. Un robot-chien vient de faire une ronde d'inspection.\n"
        f"Rapport du robot (JSON) : {json.dumps(rapport, ensure_ascii=False)}\n"
        + (f"Température normale pour cette zone : entre {tmin} et {tmax} °C.\n" if tmin is not None else "")
        + f"Choisis un niveau d'alerte parmi : {', '.join(niveaux)}.\n"
        "- RAS : rien d'anormal.\n"
        "- À surveiller : petite anomalie ou valeur un peu haute, pas de danger immédiat.\n"
        "- Critique : danger pour les personnes ou risque de panne grave (fuite près d'un câble, odeur de brûlé, forte surchauffe...).\n"
        "Réponds en français, en JSON, avec : niveau_alerte, resume_analyse (2 phrases maximum), "
        "action_proposee (une seule action concrète pour le superviseur, 20 mots maximum)."
    )
    schema = {
        "type": "object",
        "properties": {
            "niveau_alerte": {"type": "string", "enum": niveaux},
            "resume_analyse": {"type": "string"},
            "action_proposee": {"type": "string"},
        },
        "required": ["niveau_alerte", "resume_analyse", "action_proposee"],
    }
    t0 = time.time()
    try:
        r = requests.post(f"{OLLAMA}/api/chat", timeout=300, json={
            "model": MODEL, "stream": False, "format": schema,
            "options": {"temperature": 0.2},
            "messages": [{"role": "user", "content": prompt}],
        })
        r.raise_for_status()
        res = json.loads(r.json()["message"]["content"])
        if res.get("niveau_alerte") not in niveaux or not res.get("resume_analyse"):
            raise ValueError(f"réponse incomplète : {res}")
        res["analyse_par"] = f"Agent IA ({MODEL}, Ollama) en {time.time() - t0:.0f} s"
        # Garde-fous : l'IA ne peut pas déclencher d'alerte sur un rapport normal,
        # ni classer RAS un rapport où le robot signale une anomalie.
        def niveau(debut):
            return next((n for n in niveaux if n.lower().startswith(debut)), None)
        anomalie = str(data.get("anomalie", "")).lower().startswith("oui")
        try:
            temp = float(data.get("temperature"))
        except (TypeError, ValueError):
            temp = None
        normal = (not anomalie) and temp is not None and tmax is not None and temp <= tmax
        if normal and niveau("ras") and res["niveau_alerte"] != niveau("ras"):
            res["niveau_alerte"] = niveau("ras")
            res["analyse_par"] += " + garde-fou (rapport normal)"
        elif anomalie and res["niveau_alerte"] == niveau("ras") and niveau("à surv"):
            res["niveau_alerte"] = niveau("à surv")
            res["analyse_par"] += " + garde-fou (anomalie signalée)"
    except Exception as e:
        log.warning("IA indisponible, règles de secours : %s", e)
        res = regles_secours(data, niveaux)
        res["analyse_par"] = "Règles de secours (IA indisponible)"

    out = {k: v for k, v in res.items() if k in champs or k == "analyse_par"}
    out["analyse_heure"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    return out


# ---------------------------------------------------------------- boucle
vu_le = {}


def traiter(email, role, produire):
    try:
        instances = api_get(f"/instances/accessible/{email}").get("instances", [])
    except Exception as e:
        log.warning("Liste des tâches %s impossible : %s", role, e)
        return
    for inst in instances:
        iid = inst["id"]
        etape = f"{iid}:{inst.get('currentStep')}"
        if role == "Robot":
            # Le robot met un peu de temps à faire sa ronde.
            premier = vu_le.setdefault(etape, time.time())
            if time.time() - premier < ROBOT_DELAY:
                continue
        try:
            st = api_get(f"/instances/getFormStructure/{iid}")
            if st.get("isFinished") or not st.get("formData"):
                continue
            data = st["instance"].get("data") or {}
            label = st["formData"].get("form_label", "")
            log.info("%s : je remplis « %s » (mission %s)", role, label, iid)
            reponse = produire(st["formData"], data)
            api_post(f"/instances/{iid}/submit-step", {"formData": reponse, "userEmail": email})
            log.info("%s : étape envoyée -> %s", role, {k: (v if len(str(v)) < 60 else str(v)[:57] + "...") for k, v in reponse.items()})
            vu_le.pop(etape, None)
        except Exception as e:
            log.warning("%s : échec sur %s : %s", role, iid, e)


def main():
    log.info("Passerelle V2 : API=%s  IA=%s (%s)", API, OLLAMA, MODEL)
    wait_api()
    bootstrap()
    threading.Thread(target=ensure_model, daemon=True).start()
    log.info("Prête. Robot = %s, Agent IA = %s", ROBOT, AGENT)
    while True:
        traiter(ROBOT, "Robot", rapport_robot)
        if IA_PRETE.is_set():
            traiter(AGENT, "Agent IA", analyse_ia)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
