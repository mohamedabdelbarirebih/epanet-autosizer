"""Texts of the two interfaces (English / French) and the user's saved preferences.

Findings about a network live in `engine.messages`; everything else that is shown lives here. The
language is saved in `%APPDATA%\\EPANET-AutoSizer\\settings.json`, shared by all the windows.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGES = ("en", "fr")


def resource_root() -> Path:
    """Application folder, also inside the PyInstaller bundle."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def get_settings_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "EPANET-AutoSizer" / "settings.json"
    return Path.home() / ".epanet_autosizer" / "settings.json"


def _read_settings(settings_path: Path | None = None) -> dict[str, Any]:
    path = settings_path or get_settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get_language(settings_path: Path | None = None) -> str:
    """The saved language ('en' or 'fr'); English by default."""
    lang = str(_read_settings(settings_path).get("language", DEFAULT_LANGUAGE)).strip().lower()
    return lang if lang in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE


def set_language(lang: str, settings_path: Path | None = None) -> str:
    """Save the language and return its code."""
    normalized = str(lang).strip().lower()
    if normalized not in SUPPORTED_LANGUAGES:
        normalized = DEFAULT_LANGUAGE
    path = settings_path or get_settings_path()
    data = _read_settings(path)
    data["language"] = normalized
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass
    return normalized


# key: (English, French)
TEXTS: dict[str, tuple[str, str]] = {
    # -- companion button and installation
    "companion_btn": ("Auto-Size", "Dimensionner"),
    "install_title": ("EPANET Auto-Sizer", "EPANET Auto-Sizer"),
    "install_ok": (
        "Installed. The tool now starts with Windows.\n\nOpen a network in EPANET, then click the floating \u201cAuto-Size\u201d button or press Ctrl+Shift+S.",
        "Installation terminée. L'outil démarre maintenant avec Windows.\n\nOuvrez un réseau dans EPANET, puis cliquez sur le bouton flottant « Dimensionner » ou appuyez sur Ctrl+Shift+S.",
    ),
    "install_fail": ("The installation did not work:\n{error}", "L'installation n'a pas fonctionné :\n{error}"),
    "uninstall_title": ("EPANET Auto-Sizer", "EPANET Auto-Sizer"),
    "uninstall_ok": (
        "The tool no longer starts with Windows.",
        "L'outil ne démarre plus avec Windows.",
    ),
    "uninstall_not_found": (
        "The tool was not set to start with Windows.",
        "L'outil n'était pas configuré pour démarrer avec Windows.",
    ),
    # -- steps
    "app_title": ("EPANET Auto-Sizer", "EPANET Auto-Sizer"),
    "studio_title": ("EPANET Auto-Sizer Studio", "EPANET Auto-Sizer Studio"),
    "app_tagline": (
        "Finds the diameter and pressure class of every pipe.",
        "Trouve le diamètre et la classe de pression de chaque conduite.",
    ),
    "made_by": ("Made by {name}", "Réalisé par {name}"),
    "step_network": ("Network", "Réseau"),
    "step_rules": ("Rules", "Règles"),
    "step_result": ("Result", "Résultat"),
    "back": ("Back", "Retour"),
    "next_rules": ("Next: the rules", "Suivant : les règles"),
    "run": ("Size the pipes", "Dimensionner"),
    "stop": ("Stop", "Arrêter"),
    "stopping": ("Stopping\u2026", "Arrêt en cours\u2026"),
    "change_rules": ("Change the rules", "Changer les règles"),
    "cancel": ("Cancel", "Annuler"),
    "apply": ("Apply", "Valider"),
    # -- step 1
    "open_title": ("Which network do you want to size?", "Quel réseau voulez-vous dimensionner ?"),
    "open_help": (
        "Choose the .net or .inp file you made in EPANET. Your file is only read, never changed at this stage.",
        "Choisissez le fichier .net ou .inp fait dans EPANET. Votre fichier est seulement lu, jamais modifié à cette étape.",
    ),
    "open_file": ("Open a network", "Ouvrir un réseau"),
    "open_other": ("Open another", "Ouvrir un autre"),
    "try_example": ("Try with an example", "Essayer avec un exemple"),
    "upload_label": ("Drop your .net or .inp file here", "Déposez ici votre fichier .net ou .inp"),
    "example_name": ("Example network", "Réseau d'exemple"),
    "in_epanet": ("Last opened in EPANET: {name}", "Dernier ouvert dans EPANET : {name}"),
    "use_it": ("Use it", "Utiliser"),
    "saved_at": (
        "Last saved {when}. If you changed it since, save it in EPANET and reload.",
        "Dernier enregistrement : {when}. Si vous l'avez modifié depuis, enregistrez-le dans EPANET puis rechargez.",
    ),
    "reload": ("Reload", "Recharger"),
    "file_type_networks": ("EPANET networks", "Réseaux EPANET"),
    "file_type_csv": ("CSV tables", "Tableaux CSV"),
    "file_type_all": ("All files", "Tous les fichiers"),
    "loading": ("Opening and checking the network\u2026", "Ouverture et vérification du réseau\u2026"),
    "checks_title": ("Check of your network", "Vérification du réseau"),
    "checks_ready": ("The network is ready.", "Le réseau est prêt."),
    "checks_attention": ("The network can be sized. Please read the notes below.", "Le réseau peut être dimensionné. Lisez les remarques ci-dessous."),
    "checks_blocked": (
        "This network cannot be sized yet. Correct the points in red in EPANET, save, then reload.",
        "Ce réseau ne peut pas encore être dimensionné. Corrigez les points en rouge dans EPANET, enregistrez, puis rechargez.",
    ),
    "cannot_open": ("This file cannot be used", "Ce fichier ne peut pas être utilisé"),
    "n_junctions": ("junction|junctions", "nœud|nœuds"),
    "n_pipes": ("pipe|pipes", "conduite|conduites"),
    "n_sources": ("reservoir|reservoirs", "bâche|bâches"),
    "n_tanks": ("tank|tanks", "réservoir|réservoirs"),
    "n_pumps": ("pump|pumps", "pompe|pompes"),
    "n_valves": ("valve|valves", "vanne|vannes"),
    "snapshot": ("one instant", "un instant"),
    "duration_hours": ("{hours:g} h simulated", "{hours:g} h simulées"),
    # -- step 2
    "rules_title": ("What must the network respect?", "Que doit respecter le réseau ?"),
    "preset_standard": ("Town", "Ville"),
    "preset_standard_help": ("20 m of pressure, 1.5 m/s at most", "20 m de pression, 1,5 m/s au plus"),
    "preset_rural": ("Village", "Village"),
    "preset_rural_help": ("10 m of pressure, 1.8 m/s at most", "10 m de pression, 1,8 m/s au plus"),
    "preset_fire": ("Town + fire", "Ville + incendie"),
    "preset_fire_help": ("Town, and 17 L/s at a hydrant", "Ville, et 17 L/s à un poteau"),
    "preset_use": ("Use these rules", "Prendre ces règles"),
    "preset_used": ("In use", "En service"),
    "preset_own": ("My own rules", "Mes propres règles"),
    "p_min": ("Minimum pressure", "Pression minimale"),
    "p_min_help": ("At every junction that uses water, at every hour.", "À chaque nœud qui consomme, à toute heure."),
    "v_max": ("Maximum velocity", "Vitesse maximale"),
    "v_max_help": ("In every pipe, at every hour.", "Dans chaque conduite, à toute heure."),
    "d_min_mm": ("Smallest diameter", "Plus petit diamètre"),
    "d_min_mm_help": ("Smallest DN that may be chosen.", "Plus petit DN autorisé."),
    "limit_unknown": ("Looking at what your source can give\u2026", "Analyse de ce que votre source peut donner\u2026"),
    "limit_ok": (
        "Your source can give up to about {best:.1f} m at the hardest junction ({node}). The limit of {pmin:g} m is possible.",
        "Votre source peut donner jusqu'à environ {best:.1f} m au nœud le plus défavorable ({node}). La limite de {pmin:g} m est possible.",
    ),
    "limit_tight": (
        "Your source gives about {best:.1f} m at most at {node}. The limit of {pmin:g} m is just possible, with very large pipes.",
        "Votre source donne au plus environ {best:.1f} m au nœud {node}. La limite de {pmin:g} m est à peine possible, avec de très grandes conduites.",
    ),
    "limit_bad": (
        "Your source gives about {best:.1f} m at most at {node}, even with the largest pipes. {pmin:g} m is out of reach.",
        "Votre source donne au plus environ {best:.1f} m au nœud {node}, même avec les plus grandes conduites. {pmin:g} m est hors d'atteinte.",
    ),
    "use_value": ("Use {value:g} m", "Prendre {value:g} m"),
    "fire_switch": ("Check a fire", "Vérifier un incendie"),
    "fire_help": (
        "Tests the network with one hydrant open, at every hour of the simulation.",
        "Teste le réseau avec un poteau ouvert, à chaque heure de la simulation.",
    ),
    "fire_flow_ls": ("Fire flow", "Débit d'incendie"),
    "fire_flow_p_min": ("Pressure left during the fire", "Pression restante pendant l'incendie"),
    "fire_duration_h": ("Duration of the fire", "Durée de l'incendie"),
    "fire_use_reserve": ("The fire may use the tank reserve", "L'incendie peut utiliser la réserve des réservoirs"),
    "hydrants": ("Hydrants", "Poteaux d'incendie"),
    "hydrants_none": ("Choose the hydrants", "Choisir les poteaux"),
    "hydrants_some": ("{n} chosen: {names}", "{n} choisi(s) : {names}"),
    "hydrants_title": ("Where are the hydrants?", "Où sont les poteaux d'incendie ?"),
    "hydrants_prompt": (
        "One fire at a time is tested at each junction you tick.",
        "Un seul incendie à la fois est testé à chaque nœud coché.",
    ),
    "hydrants_suggest": ("Suggest the hardest ones", "Proposer les plus défavorables"),
    "more_settings": ("More settings", "Plus de réglages"),
    "less_settings": ("Fewer settings", "Moins de réglages"),
    "group_catalog": ("Pipes", "Conduites"),
    "group_pn": ("Pressure class (PN)", "Classe de pression (PN)"),
    "group_advisory": ("Advice only, never blocks", "Conseils, jamais bloquants"),
    "v_min": ("Low velocity notice", "Alerte vitesse faible"),
    "p_max": ("High pressure notice", "Alerte pression forte"),
    "min_pn_bar": ("Smallest PN", "Plus petit PN"),
    "pn_safety_factor": ("PN safety factor", "Coefficient de sécurité du PN"),
    "pn_margin_bar": ("PN margin", "Marge du PN"),
    "check_static_pressure_for_pn": (
        "The PN also resists the pressure at night (no use)",
        "Le PN résiste aussi à la pression de nuit (sans consommation)",
    ),
    "demand_nodes_only": (
        "Minimum pressure only where water is used",
        "Pression minimale seulement là où l'eau est consommée",
    ),
    "update_roughness": (
        "Use the roughness of the catalogue for new pipes",
        "Utiliser la rugosité du catalogue pour les nouvelles conduites",
    ),
    "catalogue": ("Catalogue", "Catalogue"),
    "catalogue_full": ("PE100, all PN (271 pipes)", "PE100, tous les PN (271 conduites)"),
    "catalogue_pn": ("PE100, {pn} only", "PE100, {pn} seulement"),
    "catalogue_own": ("My catalogue (CSV)\u2026", "Mon catalogue (CSV)\u2026"),
    "catalogue_waiting": (
        "Download the table below to see the columns to fill, then drop your own file here.",
        "Téléchargez le tableau ci-dessous pour voir les colonnes à remplir, puis déposez votre fichier ici.",
    ),
    "catalogue_download": ("Download this catalogue (.csv)", "Télécharger ce catalogue (.csv)"),
    "catalogue_loaded": ("{name} ({n} pipes)", "{name} ({n} conduites)"),
    "fixed_pipes": ("Pipes not to change", "Conduites à ne pas modifier"),
    "fixed_none": ("None", "Aucune"),
    "fixed_some": ("{n} pipe(s): {names}", "{n} conduite(s) : {names}"),
    "fixed_title": ("Which pipes must stay as they are?", "Quelles conduites doivent rester telles quelles ?"),
    "fixed_prompt": (
        "For example existing pipes. They keep their diameter; the others adapt.",
        "Par exemple les conduites existantes. Elles gardent leur diamètre ; les autres s'adaptent.",
    ),
    "search": ("Search\u2026", "Rechercher\u2026"),
    "list_more": ("{n} more: type a name to find them.", "{n} de plus : tapez un nom pour les trouver."),
    "select_none": ("Clear", "Tout décocher"),
    "settings_wrong": ("Please correct the fields in red.", "Corrigez les champs en rouge."),
    # -- calculation
    "running_title": ("Looking for the best pipes\u2026", "Recherche des meilleures conduites\u2026"),
    "phase_start": ("Preparing the simulation", "Préparation de la simulation"),
    "phase_init": ("Finding out what the source can give", "Analyse de ce que la source peut donner"),
    "phase_velocity": ("Enlarging the pipes where water is too fast", "Agrandissement là où l'eau va trop vite"),
    "phase_pressure": ("Enlarging the pipes that lose too much pressure", "Agrandissement là où trop de pression se perd"),
    "phase_pn": ("Choosing the pressure classes", "Choix des classes de pression"),
    "phase_refine": ("Looking for smaller pipes that still respect the rules", "Recherche de conduites plus petites qui respectent les règles"),
    "running_note": (
        "This takes a few seconds for most networks, up to a few minutes for very large ones. If you stop, the best solution found so far is kept.",
        "Quelques secondes pour la plupart des réseaux, quelques minutes pour les très grands. Si vous arrêtez, la meilleure solution trouvée est gardée.",
    ),
    # -- step 3
    "verdict_ok": ("Every rule is respected", "Toutes les règles sont respectées"),
    "verdict_ok_text": (
        "The network works with the pipes below. EPANET simulated it to confirm.",
        "Le réseau fonctionne avec les conduites ci-dessous. EPANET l'a simulé pour le confirmer.",
    ),
    "verdict_warn_text": (
        "The network works with the pipes below. Please read the points to check.",
        "Le réseau fonctionne avec les conduites ci-dessous. Lisez les points à vérifier.",
    ),
    "verdict_bad": ("{n} rule cannot be respected|{n} rules cannot be respected", "{n} règle ne peut pas être respectée|{n} règles ne peuvent pas être respectées"),
    "verdict_bad_text": (
        "Below is the nearest solution. Read why, and what you can do about it.",
        "Voici la solution la plus proche. Lisez pourquoi, et ce que vous pouvez faire.",
    ),
    "verdict_unreliable": ("This result must not be used", "Ce résultat ne doit pas être utilisé"),
    "verdict_unreliable_text": (
        "EPANET could not balance this network. See below.",
        "EPANET n'a pas pu équilibrer ce réseau. Voir ci-dessous.",
    ),
    "kpi_pmin": ("Lowest pressure", "Pression la plus basse"),
    "kpi_vmax": ("Highest velocity", "Vitesse la plus haute"),
    "kpi_fire": ("Lowest pressure in a fire", "Pression min. en incendie"),
    "kpi_dn": ("Diameters used", "Diamètres utilisés"),
    "kpi_rule": ("rule: {value}", "règle : {value}"),
    "no_water": ("no water", "pas d'eau"),
    "tab_todo": ("To read", "À lire"),
    "tab_pipes": ("Pipes", "Conduites"),
    "tab_nodes": ("Junctions", "Nœuds"),
    "tab_map": ("Map", "Carte"),
    "tab_bill": ("Lengths by diameter", "Longueurs par diamètre"),
    "nothing_to_say": ("Nothing to report.", "Rien à signaler."),
    "fix_p_min": ("Try again with {value:g} m", "Recommencer avec {value:g} m"),
    "save_open": ("Save and open in EPANET", "Enregistrer et ouvrir dans EPANET"),
    "save_as": ("Save as\u2026", "Enregistrer sous\u2026"),
    "export_table": ("Export the table", "Exporter le tableau"),
    "open_studio": ("Open the Studio", "Ouvrir le Studio"),
    "studio_starting": ("The Studio opens in your browser in a few seconds.", "Le Studio s'ouvre dans votre navigateur dans quelques secondes."),
    "saved": ("Saved and checked: {name}", "Enregistré et vérifié : {name}"),
    "saved_backup": ("Your previous file was kept as {name}.", "Votre ancien fichier est conservé : {name}."),
    "saved_original_safe": ("Your original file was not changed.", "Votre fichier d'origine n'a pas été modifié."),
    "saved_no_epanet": (
        "EPANET was not found on this computer. Open the file yourself from EPANET.",
        "EPANET est introuvable sur cet ordinateur. Ouvrez le fichier vous-même depuis EPANET.",
    ),
    "exported": ("Table exported: {name}", "Tableau exporté : {name}"),
    "save_unreliable": (
        "This result cannot be saved because EPANET could not balance the network.",
        "Ce résultat ne peut pas être enregistré : EPANET n'a pas pu équilibrer le réseau.",
    ),
    "save_with_problems_title": ("Some rules are not respected", "Des règles ne sont pas respectées"),
    "save_with_problems": (
        "This solution does not respect every rule. Save it anyway?",
        "Cette solution ne respecte pas toutes les règles. L'enregistrer quand même ?",
    ),
    "download_inp": ("Download for EPANET (.inp)", "Télécharger pour EPANET (.inp)"),
    "download_csv": ("Download the table (.csv)", "Télécharger le tableau (.csv)"),
    "download_with_problems": (
        "Careful: this solution does not respect every rule.",
        "Attention : cette solution ne respecte pas toutes les règles.",
    ),
    "language": ("Language", "Langue"),
    # -- tables
    "col_pipe": ("Pipe", "Conduite"),
    "col_from": ("From", "De"),
    "col_to": ("To", "À"),
    "col_length": ("Length (m)", "Longueur (m)"),
    "col_old": ("Before, inside (mm)", "Avant, intérieur (mm)"),
    "col_new": ("New pipe", "Nouvelle conduite"),
    "col_inner": ("Inside diameter (mm)", "Diamètre intérieur (mm)"),
    "col_flow": ("Highest flow (L/s)", "Débit max (L/s)"),
    "col_velocity": ("Highest velocity (m/s)", "Vitesse max (m/s)"),
    "col_headloss": ("Highest head loss (m)", "Perte de charge max (m)"),
    "col_pressure_bar": ("Highest pressure (bar)", "Pression max (bar)"),
    "col_state": ("State", "État"),
    "col_node": ("Junction", "Nœud"),
    "col_elevation": ("Elevation (m)", "Altitude (m)"),
    "col_demand": ("Highest demand (L/s)", "Demande max (L/s)"),
    "col_pmin": ("Lowest pressure (m)", "Pression min (m)"),
    "col_pmax": ("Highest pressure (m)", "Pression max (m)"),
    "col_count": ("Pipes", "Conduites"),
    "state_ok": ("OK", "OK"),
    "state_fixed": ("Not changed", "Non modifiée"),
    "state_fast": ("Too fast", "Trop rapide"),
    "state_slow": ("Slow", "Lente"),
    "state_idle": ("No flow", "Sans débit"),
    "state_pn": ("PN too low", "PN trop faible"),
    "state_low": ("Too low", "Trop basse"),
    "state_high": ("High", "Forte"),
    "state_dry": ("No water", "Sans eau"),
    "state_suction": ("Pump suction", "Aspiration de pompe"),
    "state_free": ("No limit here", "Sans limite ici"),
    # -- map
    "map_show": ("Colours show", "Les couleurs montrent"),
    "map_alt": ("Map of the network {name}", "Carte du réseau {name}"),
    "map_width": ("Wider lines are larger pipes. Scroll to zoom, drag to move.", "Un trait plus large est une conduite plus grande. Molette pour zoomer, glisser pour déplacer."),
    "map_low": ("Junction with a problem", "Nœud avec un problème"),
    "map_bad_pipe": ("Pipe with a problem", "Conduite avec un problème"),
    "metric_state": ("State", "État"),
    "map_labels": ("Names", "Noms"),
    "map_no_coordinates": (
        "This file has no map coordinates, so the network cannot be drawn.",
        "Ce fichier n'a pas de coordonnées : le réseau ne peut pas être dessiné.",
    ),
    "map_hint": ("Point at a pipe or a junction to see its values.", "Pointez une conduite ou un nœud pour voir ses valeurs."),
    "legend_reservoir": ("Reservoir", "Bâche"),
    "legend_tank": ("Tank", "Réservoir"),
    "legend_pump": ("Pump", "Pompe"),
    "legend_valve": ("Valve", "Vanne"),
    "metric_dn": ("Diameter DN (mm)", "Diamètre DN (mm)"),
    "metric_velocity": ("Highest velocity (m/s)", "Vitesse max (m/s)"),
    "metric_headloss": ("Highest head loss (m)", "Perte de charge max (m)"),
    "metric_pmin": ("Lowest pressure (m)", "Pression min (m)"),
}


def t(key: str, lang: str | None = None, **values: Any) -> str:
    """The text `key` in `lang` (or the saved language)."""
    active = lang if lang in SUPPORTED_LANGUAGES else get_language()
    entry = TEXTS.get(key)
    if entry is None:
        return key
    template = entry[SUPPORTED_LANGUAGES.index(active)]
    if not values:
        return template
    if active == "fr":
        values = {k: _French(v) if isinstance(v, float) else v for k, v in values.items()}
    return template.format(**values)


class _French(float):
    """A number written with a decimal comma."""

    def __format__(self, spec: str) -> str:
        return super().__format__(spec).replace(".", ",")
