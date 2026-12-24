"""Every finding shown to the user: what it is, and what to do about it, in English and French.

The engine only reports a code and its values (`Issue`). The wording lives here, so both interfaces
and both languages always say the same thing.
"""

from __future__ import annotations

import string
from dataclasses import dataclass, field
from typing import Any

BLOCKER = "blocker"  # sizing cannot start, or its result must not be used
PROBLEM = "problem"  # a design rule is not met
WARNING = "warning"  # worth checking
INFO = "info"
OK = "ok"
SEVERITY_ORDER = {BLOCKER: 0, PROBLEM: 1, WARNING: 2, INFO: 3, OK: 4}
NO_WATER_M = -10.0  # below absolute vacuum: EPANET's way of saying that no water arrives


@dataclass
class Issue:
    """One finding. `fix` is an optional one-click change: (setting name, value)."""

    code: str
    severity: str = WARNING
    params: dict[str, Any] = field(default_factory=dict)
    nodes: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    fix: tuple[str, float] | None = None

    def title(self, lang: str = "en") -> str:
        return self._text(lang, 0)

    def advice(self, lang: str = "en") -> str:
        return self._text(lang, 1)

    def text(self, lang: str = "en") -> str:
        return f"{self.title(lang)} {self.advice(lang)}".strip()

    def _text(self, lang: str, part: int) -> str:
        entry = MESSAGES.get(self.code)
        if entry is None:
            return self.code if part == 0 else ""
        template = entry.get(lang, entry["en"])[part]
        values = dict(self.params)
        values.setdefault("nodes", self.nodes)
        values.setdefault("links", self.links)
        values.setdefault("n_nodes", len(self.nodes))
        values.setdefault("n_links", len(self.links))
        return _Formatter(lang).format(template, **values)


class Pressure(float):
    """A pressure in metres, written in full in the reader's language (or as “no water”)."""


class _Formatter(string.Formatter):
    """Shortens long ID lists and writes decimals the way the language does."""

    def __init__(self, lang: str) -> None:
        self.lang = lang

    def format_field(self, value: Any, spec: str) -> str:
        if isinstance(value, (list, tuple)):
            shown = ", ".join(str(v) for v in value[:6])
            extra = len(value) - 6
            if extra > 0:
                shown += f" (+{extra} more)" if self.lang == "en" else f" (+{extra} autres)"
            return shown
        if isinstance(value, Pressure):
            return pressure_text(float(value), self.lang)
        text = super().format_field(value, spec)
        return text.replace(".", ",") if self.lang == "fr" and isinstance(value, float) else text


def clock(seconds: float) -> str:
    """Simulation time as h:mm."""
    minutes = int(round(seconds / 60.0))
    return f"{minutes // 60}:{minutes % 60:02d}"


def pressure_text(value: float, lang: str = "en") -> str:
    """A pressure for display; an impossible one is shown as an absence of water."""
    if value != value or value < NO_WATER_M:
        return "no water" if lang == "en" else "pas d'eau"
    text = f"{value:.1f} m"
    return text.replace(".", ",") if lang == "fr" else text


# EPANET input errors, by code
EPANET_ERRORS: dict[int, tuple[str, str]] = {
    201: ("this line is not written correctly", "cette ligne est mal écrite"),
    202: ("a value is not a valid number", "une valeur n'est pas un nombre valide"),
    203: ("it uses a node that does not exist", "elle utilise un nœud qui n'existe pas"),
    204: ("it uses a pipe, pump or valve that does not exist", "elle utilise une conduite, pompe ou vanne qui n'existe pas"),
    205: ("it uses a time pattern that does not exist", "elle utilise une courbe de modulation qui n'existe pas"),
    206: ("it uses a curve that does not exist", "elle utilise une courbe qui n'existe pas"),
    207: ("a check valve cannot be controlled", "un clapet anti-retour ne peut pas être commandé"),
    208: ("its pressure limits for demand are not valid", "ses limites de pression pour la demande ne sont pas valides"),
    209: ("a node has a value that is not allowed", "un nœud a une valeur interdite"),
    211: ("a pipe, pump or valve has a value that is not allowed", "une conduite, pompe ou vanne a une valeur interdite"),
    213: ("an option has a value that is not allowed", "une option a une valeur interdite"),
    214: ("the line is too long", "la ligne est trop longue"),
    215: ("the same name is used twice", "le même nom est utilisé deux fois"),
    219: ("a valve is connected directly to a tank or reservoir", "une vanne est reliée directement à un réservoir"),
    220: ("two valves are connected in a way EPANET does not allow", "deux vannes sont reliées d'une façon interdite par EPANET"),
    222: ("a pipe starts and ends at the same node", "une conduite commence et finit au même nœud"),
    225: ("the levels of a tank are not consistent", "les niveaux d'un réservoir ne sont pas cohérents"),
    226: ("a pump has no curve and no power", "une pompe n'a ni courbe ni puissance"),
    227: ("a pump has a curve that is not valid", "une pompe a une courbe non valide"),
    230: ("a curve is not in increasing order", "une courbe n'est pas dans l'ordre croissant"),
    233: ("a node is not connected to anything", "un nœud n'est relié à rien"),
    250: ("a name contains characters that are not allowed", "un nom contient des caractères interdits"),
    252: ("a name is too long or not valid", "un nom est trop long ou non valide"),
}


def epanet_error_text(code: int, lang: str) -> str:
    pair = EPANET_ERRORS.get(code)
    if pair is None:
        return "EPANET cannot read it" if lang == "en" else "EPANET ne peut pas la lire"
    return pair[0] if lang == "en" else pair[1]


# code -> {language: (title, advice)}
MESSAGES: dict[str, dict[str, tuple[str, str]]] = {
    # ------------------------------------------------------------ reading the file
    "file_missing": {
        "en": ("The file was not found: {name}.", "It may have been moved or renamed. Open it again from its folder."),
        "fr": ("Le fichier est introuvable : {name}.", "Il a peut-être été déplacé ou renommé. Ouvrez-le à nouveau depuis son dossier."),
    },
    "file_unreadable": {
        "en": ("Windows does not let the tool read {name}.", "Close the program that uses it, or copy it to another folder. ({reason})"),
        "fr": ("Windows ne permet pas de lire {name}.", "Fermez le programme qui l'utilise, ou copiez-le dans un autre dossier. ({reason})"),
    },
    "file_empty": {
        "en": ("The file {name} is empty.", "In EPANET, save your project again, then open it here."),
        "fr": ("Le fichier {name} est vide.", "Dans EPANET, enregistrez à nouveau votre projet, puis ouvrez-le ici."),
    },
    "file_not_epanet": {
        "en": ("{name} is not an EPANET network.", "Choose the .net file you save in EPANET, or an .inp file made with File > Export > Network."),
        "fr": ("{name} n'est pas un réseau EPANET.", "Choisissez le fichier .net enregistré par EPANET, ou un .inp créé avec Fichier > Exporter > Réseau."),
    },
    "file_swmm": {
        "en": ("{name} is a SWMM file (drainage), not an EPANET network.", "This tool sizes drinking-water networks made in EPANET."),
        "fr": ("{name} est un fichier SWMM (assainissement), pas un réseau EPANET.", "Cet outil dimensionne les réseaux d'eau potable faits dans EPANET."),
    },
    "file_net_damaged": {
        "en": ("This .net file cannot be decoded.", "Open it in EPANET, use File > Export > Network to make an .inp file, then open that file here."),
        "fr": ("Ce fichier .net ne peut pas être décodé.", "Ouvrez-le dans EPANET, utilisez Fichier > Exporter > Réseau pour créer un .inp, puis ouvrez ce fichier ici."),
    },
    "epanet_line_error_en_fr": {
        "en": ("EPANET found an error in the {section} part: {what_en}.", "Line: {line}. Correct it in EPANET, save, and open the file again."),
        "fr": ("EPANET a trouvé une erreur dans la partie {section} : {what_fr}.", "Ligne : {line}. Corrigez-la dans EPANET, enregistrez, puis rouvrez le fichier."),
    },
    "pump_power_only": {
        "en": ("Pump described only by its power: {links}.", "Its highest pressure cannot be known, so the PN is based on the pressure while it runs. Enter the pump curve in EPANET for a safe PN."),
        "fr": ("Pompe décrite seulement par sa puissance : {links}.", "Sa pression maximale est inconnue : le PN est choisi d'après la pression en marche. Entrez la courbe de pompe dans EPANET pour un PN sûr."),
    },
    "pump_no_curve": {
        "en": ("Pump {pump} has no curve and no power, so EPANET cannot run.", "In EPANET, double-click the pump and fill \u201cPump Curve\u201d or \u201cPower\u201d. If you do not need it, delete it."),
        "fr": ("La pompe {pump} n'a ni courbe ni puissance : EPANET ne peut pas calculer.", "Dans EPANET, double-cliquez sur la pompe et remplissez « Courbe de pompe » ou « Puissance ». Si elle est inutile, supprimez-la."),
    },
    "epanet_refused": {
        "en": ("EPANET refuses this network (error {code}).", "Open it in EPANET and press Run to see the reason. {details}"),
        "fr": ("EPANET refuse ce réseau (erreur {code}).", "Ouvrez-le dans EPANET et lancez la simulation pour voir la raison. {details}"),
    },
    "epanet_crash": {
        "en": ("This file makes EPANET itself crash.", "One value is written in a way EPANET cannot read (often a time in [TIMES]). Open the file in EPANET, check the times and options, and save it again."),
        "fr": ("Ce fichier fait planter EPANET lui-même.", "Une valeur est écrite d'une façon qu'EPANET ne peut pas lire (souvent un temps dans [TIMES]). Ouvrez le fichier dans EPANET, vérifiez les temps et les options, puis enregistrez-le."),
    },
    "epanet_timeout": {
        "en": ("EPANET did not finish simulating this network.", "Use a shorter duration or a longer time step (for example 1:00) in EPANET's Times options."),
        "fr": ("EPANET n'a pas fini de simuler ce réseau.", "Utilisez une durée plus courte ou un pas de temps plus long (par exemple 1:00) dans les options de temps d'EPANET."),
    },
    "epanet_no_solution": {
        "en": ("EPANET cannot calculate this network.", "Usually a part of the network has no reservoir or tank, or a value is impossible. {details}"),
        "fr": ("EPANET ne peut pas calculer ce réseau.", "En général, une partie du réseau n'a pas de réservoir, ou une valeur est impossible. {details}"),
    },
    "model_not_readable": {
        "en": ("EPANET reads this file, but the tool cannot understand a part of it.", "Technical detail: {reason}"),
        "fr": ("EPANET lit ce fichier, mais l'outil n'en comprend pas une partie.", "Détail technique : {reason}"),
    },
    "no_nodes": {
        "en": ("The network is empty: there are not enough nodes.", "Draw at least one reservoir (or tank), one junction and one pipe in EPANET."),
        "fr": ("Le réseau est vide : il n'y a pas assez de nœuds.", "Dessinez au moins un réservoir, un nœud et une conduite dans EPANET."),
    },
    "no_source": {
        "en": ("There is no reservoir and no tank: water has nowhere to come from.", "Add a reservoir or a tank in EPANET and connect it to the network."),
        "fr": ("Il n'y a aucun réservoir : l'eau ne vient de nulle part.", "Ajoutez un réservoir dans EPANET et reliez-le au réseau."),
    },
    "no_pipes": {
        "en": ("There is no pipe to size in this network.", "Draw the pipes in EPANET first."),
        "fr": ("Il n'y a aucune conduite à dimensionner dans ce réseau.", "Dessinez d'abord les conduites dans EPANET."),
    },
    # ------------------------------------------------------------ checking the network
    "no_demand": {
        "en": ("No junction uses any water: all demands are 0.", "Without demand there is no flow, so no pipe can be sized. Enter the Base Demand of the junctions in EPANET."),
        "fr": ("Aucun nœud ne consomme d'eau : toutes les demandes sont à 0.", "Sans demande il n'y a pas de débit, donc rien à dimensionner. Saisissez la demande de base des nœuds dans EPANET."),
    },
    "island": {
        "en": ("{n_nodes} junction(s) are not connected to any reservoir or tank: {nodes}.", "Often two pipes look joined on the map but do not share the same node. Connect them in EPANET."),
        "fr": ("{n_nodes} nœud(s) ne sont reliés à aucun réservoir : {nodes}.", "Souvent, deux conduites semblent jointes sur la carte mais ne partagent pas le même nœud. Reliez-les dans EPANET."),
    },
    "closed_supply": {
        "en": ("{n_nodes} junction(s) receive no water in the file as it is: {nodes}.", "A closed pipe, a stopped pump or an empty tank cuts them off at {time}. Check this in EPANET."),
        "fr": ("{n_nodes} nœud(s) ne reçoivent pas d'eau dans le fichier actuel : {nodes}.", "Une conduite fermée, une pompe arrêtée ou un réservoir vide les isole à {time}. Vérifiez dans EPANET."),
    },
    "flat_elevations": {
        "en": ("All junctions have elevation 0.", "Pressure depends on elevation. If your ground is not flat, enter the elevations in EPANET first."),
        "fr": ("Tous les nœuds ont une altitude de 0.", "La pression dépend de l'altitude. Si votre terrain n'est pas plat, saisissez d'abord les altitudes dans EPANET."),
    },
    "same_lengths": {
        "en": ("{count} of {total} pipes have exactly the same length ({length:g} m).", "This is often EPANET's default value. Check that the real lengths were entered."),
        "fr": ("{count} conduites sur {total} ont exactement la même longueur ({length:g} m).", "C'est souvent la valeur par défaut d'EPANET. Vérifiez que les vraies longueurs ont été saisies."),
    },
    "tiny_lengths": {
        "en": ("{n_links} pipe(s) are shorter than 1 m: {links}.", "Check their length and the units of the file."),
        "fr": ("{n_links} conduite(s) font moins de 1 m : {links}.", "Vérifiez leur longueur et les unités du fichier."),
    },
    "roughness_formula": {
        "en": ("The roughness values do not fit the {formula} formula.", "The file probably mixes two formulas. Sizing with the catalogue roughness (the default) avoids the problem."),
        "fr": ("Les rugosités ne correspondent pas à la formule {formula}.", "Le fichier mélange sans doute deux formules. Le dimensionnement avec la rugosité du catalogue (par défaut) évite le problème."),
    },
    "manning_roughness": {
        "en": ("This file uses the Chezy-Manning formula.", "The catalogue has no Manning values, so the roughness of your pipes is kept as it is."),
        "fr": ("Ce fichier utilise la formule de Chezy-Manning.", "Le catalogue n'a pas de valeurs de Manning : la rugosité de vos conduites est donc conservée."),
    },
    "pumps_valves": {
        "en": ("Pumps ({pumps}) and valves ({valves}) are kept as they are.", "Only pipes are sized. Check the pumps and valves again after sizing."),
        "fr": ("Les pompes ({pumps}) et les vannes ({valves}) sont conservées telles quelles.", "Seules les conduites sont dimensionnées. Vérifiez les pompes et les vannes après le dimensionnement."),
    },
    "snapshot_tanks": {
        "en": ("The file simulates one single moment, not a full day.", "The filling and emptying of the tanks is therefore not checked. To check it, set Total Duration to 24 in EPANET."),
        "fr": ("Le fichier simule un seul instant, pas une journée complète.", "Le remplissage et la vidange des réservoirs ne sont donc pas vérifiés. Pour le faire, mettez la durée totale à 24 dans EPANET."),
    },
    "net_quality_dropped": {
        "en": ("A .net file was opened: the result will be saved as an .inp file.", "EPANET opens both. Water-quality settings and map labels are not copied."),
        "fr": ("Un fichier .net a été ouvert : le résultat sera enregistré en .inp.", "EPANET ouvre les deux. Les réglages de qualité de l'eau et les étiquettes de la carte ne sont pas copiés."),
    },
    "ok_opens": {
        "en": ("EPANET opens and simulates the file.", ""),
        "fr": ("EPANET ouvre et simule le fichier.", ""),
    },
    "ok_connected": {
        "en": ("Every junction is connected to a source.", ""),
        "fr": ("Tous les nœuds sont reliés à une source.", ""),
    },
    "ok_demand": {
        "en": ("Highest total demand: {demand:.1f} L/s.", ""),
        "fr": ("Demande totale maximale : {demand:.1f} L/s.", ""),
    },
    # ------------------------------------------------------------ settings
    "setting_not_number": {
        "en": ("\u201c{label}\u201d must be a number.", ""),
        "fr": ("« {label} » doit être un nombre.", ""),
    },
    "setting_range": {
        "en": ("\u201c{label}\u201d must be between {low:g} and {high:g}.", ""),
        "fr": ("« {label} » doit être entre {low:g} et {high:g}.", ""),
    },
    "setting_order": {
        "en": ("\u201c{low_label}\u201d must be smaller than \u201c{high_label}\u201d.", ""),
        "fr": ("« {low_label} » doit être plus petit que « {high_label} ».", ""),
    },
    "catalog_no_dn": {
        "en": ("The catalogue has no pipe of DN {dmin:g} or larger.", "Choose a smaller minimum diameter, or another catalogue."),
        "fr": ("Le catalogue n'a aucune conduite de DN {dmin:g} ou plus.", "Choisissez un diamètre minimal plus petit, ou un autre catalogue."),
    },
    "catalog_unreadable": {
        "en": ("The catalogue file cannot be used.", "{reason}"),
        "fr": ("Le fichier catalogue ne peut pas être utilisé.", "{reason}"),
    },
    "all_pipes_fixed": {
        "en": ("Every pipe is marked \u201cdo not change\u201d.", "Free at least one pipe so there is something to size."),
        "fr": ("Toutes les conduites sont marquées « ne pas modifier ».", "Libérez au moins une conduite pour avoir quelque chose à dimensionner."),
    },
    "fire_no_hydrant": {
        "en": ("Fire check: no hydrant is selected.", "Choose the junction(s) where the fire water is taken, or switch the fire check off."),
        "fr": ("Vérification incendie : aucun poteau n'est choisi.", "Choisissez le ou les nœuds où l'eau d'incendie est prise, ou désactivez la vérification."),
    },
    "fire_no_flow": {
        "en": ("Fire check: the fire flow is 0 L/s.", "Enter a fire flow (17 L/s is common), or switch the fire check off."),
        "fr": ("Vérification incendie : le débit d'incendie est de 0 L/s.", "Saisissez un débit (17 L/s est courant), ou désactivez la vérification."),
    },
    "fire_unknown_node": {
        "en": ("Fire check: these junctions do not exist: {nodes}.", "Choose the hydrants from the list."),
        "fr": ("Vérification incendie : ces nœuds n'existent pas : {nodes}.", "Choisissez les poteaux dans la liste."),
    },
    "pressure_limit_hint": {
        "en": ("With this source, node {node} can never have more than {best:.1f} m, even with the largest pipes.", "Raise the source, or use a minimum pressure of about {suggest:g} m."),
        "fr": ("Avec cette source, le nœud {node} n'aura jamais plus de {best:.1f} m, même avec les plus grandes conduites.", "Surélevez la source, ou prenez une pression minimale d'environ {suggest:g} m."),
    },
    # ------------------------------------------------------------ result: rules not met
    "low_pressure_limit": {
        "en": ("{n_nodes} junction(s) stay below {limit:g} m; the lowest is {node} with {value}.", "No pipe size can solve this: the source is too low. Even with the largest pipes {hard} gets only {best:.1f} m. Raise the source by about {raise_m:.1f} m, add a pump, or accept a minimum of {suggest:g} m."),
        "fr": ("{n_nodes} nœud(s) restent sous {limit:g} m ; le plus bas est {node} avec {value}.", "Aucun diamètre ne peut résoudre cela : la source est trop basse. Même avec les plus grandes conduites, {hard} n'a que {best:.1f} m. Surélevez la source d'environ {raise_m:.1f} m, ajoutez une pompe, ou acceptez un minimum de {suggest:g} m."),
    },
    "low_pressure_likely": {
        "en": ("{n_nodes} junction(s) stay below {limit:g} m; the lowest is {node} with {value}.", "No combination of pipes reached the limit: the best found for {hard} is {best:.1f} m. The source or the pump is probably too weak. Raise it by about {raise_m:.1f} m, or accept a minimum of {suggest:g} m."),
        "fr": ("{n_nodes} nœud(s) restent sous {limit:g} m ; le plus bas est {node} avec {value}.", "Aucune combinaison de conduites n'atteint la limite : le mieux trouvé pour {hard} est {best:.1f} m. La source ou la pompe est sans doute trop faible. Augmentez-la d'environ {raise_m:.1f} m, ou acceptez un minimum de {suggest:g} m."),
    },
    "low_pressure": {
        "en": ("{n_nodes} junction(s) stay below {limit:g} m; the lowest is {node} with {value}.", "Try a smaller minimum pressure, a higher source, or free the pipes marked \u201cdo not change\u201d."),
        "fr": ("{n_nodes} nœud(s) restent sous {limit:g} m ; le plus bas est {node} avec {value}.", "Essayez une pression minimale plus petite, une source plus haute, ou libérez les conduites « ne pas modifier »."),
    },
    "summit_unreachable": {
        "en": ("Junction(s) without demand have negative pressure: {nodes}.", "No pipe size can satisfy them: they are higher than the water source allows. Air and dirt could enter there. Lower the pipe route or raise the source."),
        "fr": ("Des nœuds sans demande ont une pression négative : {nodes}.", "Aucun diamètre ne peut les satisfaire : ils sont trop hauts pour la source. De l'air et des saletés pourraient y entrer. Abaissez le tracé ou surélevez la source."),
    },
    "negative_pressure": {
        "en": ("Junction(s) without demand have negative pressure: {nodes}.", "Air and dirt could enter there. Lower the pipe route or raise the source."),
        "fr": ("Des nœuds sans demande ont une pression négative : {nodes}.", "De l'air et des saletés pourraient y entrer. Abaissez le tracé ou surélevez la source."),
    },
    "tank_empties": {
        "en": ("Tank {node} runs empty at {time}, so part of the network has no water.", "This is a problem of tank volume or of inflow, not of pipes. Give the tank more volume or more inflow in EPANET."),
        "fr": ("Le réservoir {node} se vide à {time} : une partie du réseau n'a plus d'eau.", "C'est un problème de volume ou d'apport du réservoir, pas de conduites. Augmentez le volume ou l'apport dans EPANET."),
    },
    "no_water": {
        "en": ("No water reaches {n_nodes} junction(s) at {time}: {nodes}.", "A closed pipe, a stopped pump, a valve or an empty tank cuts them off. Pipe sizes cannot solve this; correct it in EPANET."),
        "fr": ("L'eau n'arrive pas à {n_nodes} nœud(s) à {time} : {nodes}.", "Une conduite fermée, une pompe arrêtée, une vanne ou un réservoir vide les isole. Les diamètres n'y peuvent rien ; corrigez-le dans EPANET."),
    },
    "high_velocity": {
        "en": ("{n_links} pipe(s) are faster than {limit:g} m/s; the fastest is {link} with {value:.2f} m/s.", "The largest pipe of the catalogue is not enough. Use a catalogue with larger pipes, or accept a higher velocity."),
        "fr": ("{n_links} conduite(s) dépassent {limit:g} m/s ; la plus rapide est {link} avec {value:.2f} m/s.", "La plus grande conduite du catalogue ne suffit pas. Utilisez un catalogue avec de plus grands diamètres, ou acceptez une vitesse plus élevée."),
    },
    "high_velocity_fixed": {
        "en": ("Pipe(s) you asked not to change are faster than {limit:g} m/s: {links}.", "Let the tool resize them, or accept a higher velocity."),
        "fr": ("Des conduites à ne pas modifier dépassent {limit:g} m/s : {links}.", "Laissez l'outil les redimensionner, ou acceptez une vitesse plus élevée."),
    },
    "high_velocity_link": {
        "en": ("{n_links} pipe(s) are faster than {limit:g} m/s; the fastest is {link} with {value:.2f} m/s.", "The flow there is set by the tanks, pumps or valves around it: a larger pipe only carries more water. Check the tank levels and the pump or valve settings in EPANET."),
        "fr": ("{n_links} conduite(s) dépassent {limit:g} m/s ; la plus rapide est {link} avec {value:.2f} m/s.", "Le débit y est imposé par les réservoirs, pompes ou vannes voisins : une conduite plus grande transporte seulement plus d'eau. Vérifiez les niveaux des réservoirs et les réglages des pompes ou vannes."),
    },
    "fire_low_pressure": {
        "en": ("Fire at {hydrant} ({start}): {node} has only {value}, less than {limit:g} m.", "{more}Use a smaller fire flow, a hydrant closer to the source, or a higher source."),
        "fr": ("Incendie à {hydrant} ({start}) : {node} n'a que {value}, moins de {limit:g} m.", "{more}Prenez un débit plus petit, un poteau plus proche de la source, ou une source plus haute."),
    },
    "fire_tank_empties": {
        "en": ("Fire at {hydrant} ({start}): tank {node} runs empty after {time}.", "The fire reserve is too small. {needed:.0f} m³ are needed for this fire alone. Give the tank more volume."),
        "fr": ("Incendie à {hydrant} ({start}) : le réservoir {node} se vide après {time}.", "La réserve d'incendie est trop petite. Cet incendie demande à lui seul {needed:.0f} m³. Augmentez le volume du réservoir."),
    },
    "pn_exceeded": {
        "en": ("{n_links} pipe(s) carry more pressure than their class allows: {links}.", "The catalogue has no pipe strong enough at this size. Use a catalogue with a higher PN, or a pressure-reducing valve."),
        "fr": ("{n_links} conduite(s) subissent plus de pression que leur classe ne permet : {links}.", "Le catalogue n'a pas de conduite assez résistante à ce diamètre. Utilisez un catalogue avec un PN plus élevé, ou un réducteur de pression."),
    },
    "not_converged": {
        "en": ("EPANET could not balance the network at {time}, so the numbers are not reliable.", "Check the pumps, valves and controls in EPANET at that hour, then size again."),
        "fr": ("EPANET n'a pas pu équilibrer le réseau à {time} : les résultats ne sont pas fiables.", "Vérifiez les pompes, vannes et commandes à cette heure dans EPANET, puis relancez."),
    },
    "unstable": {
        "en": ("EPANET hesitated between two states of a pump or valve at {time}.", "The result was accepted by EPANET, but check the pumps, valves and controls at that hour."),
        "fr": ("EPANET a hésité entre deux états d'une pompe ou d'une vanne à {time}.", "Le résultat est accepté par EPANET, mais vérifiez les pompes, vannes et commandes à cette heure."),
    },
    "iteration_limit": {
        "en": ("Sizing stopped at the {limit}-iteration limit before meeting all rules.", "A solution may still exist. Raise the limit."),
        "fr": ("Le calcul s'est arrêté à la limite de {limit} itérations avant de respecter toutes les règles.", "Une solution peut encore exister. Augmentez la limite."),
    },
    # ------------------------------------------------------------ result: worth checking
    "oversized": {
        "en": ("{n_links} pipe(s) are very wide for their flow: {links}.", "The pressure at {node} has almost no reserve, so only very wide pipes reach the limit. A source {raise_m:.1f} m higher, or a minimum pressure of about {suggest:g} m, would give normal sizes."),
        "fr": ("{n_links} conduite(s) sont très grandes pour leur débit : {links}.", "La pression à {node} n'a presque pas de réserve : seules de très grandes conduites atteignent la limite. Une source plus haute de {raise_m:.1f} m, ou une pression minimale d'environ {suggest:g} m, donnerait des tailles normales."),
    },
    "pn_static_off": {
        "en": ("Static PN check is OFF: {n_links} pipe(s) would be too weak when nobody uses water: {links}.", "Switch the static check on, unless you are sure this never happens."),
        "fr": ("Contrôle statique du PN désactivé : {n_links} conduite(s) seraient trop faibles quand personne ne consomme : {links}.", "Activez le contrôle statique, sauf si vous êtes sûr que cela n'arrive jamais."),
    },
    "pn_unknown": {
        "en": ("The pressure class of pipe(s) you did not change is unknown and was not verified: {links}.", "They must resist at least {bar:.1f} bar."),
        "fr": ("La classe de pression des conduites non modifiées est inconnue et n'a pas été vérifiée : {links}.", "Elles doivent résister à au moins {bar:.1f} bar."),
    },
    "low_velocity": {
        "en": ("Low velocity (under {limit:g} m/s) in {n_links} pipe(s): {links}.", "Common at the ends of a network. Water stays longer there; plan flushing points."),
        "fr": ("Vitesse faible (moins de {limit:g} m/s) dans {n_links} conduite(s) : {links}.", "Fréquent en bout de réseau. L'eau y reste plus longtemps ; prévoyez des purges."),
    },
    "high_pressure": {
        "en": ("High pressure (over {limit:g} m) at {n_nodes} junction(s): {nodes}.", "Highest: {value:.0f} m. A pressure-reducing valve may be useful."),
        "fr": ("Pression élevée (plus de {limit:g} m) à {n_nodes} nœud(s) : {nodes}.", "Maximum : {value:.0f} m. Un réducteur de pression peut être utile."),
    },
    "idle_pipes": {
        "en": ("{n_links} pipe(s) never carry flow and got the smallest size: {links}.", "They are closed or not used in this simulation. If they serve in an emergency, mark them \u201cdo not change\u201d."),
        "fr": ("{n_links} conduite(s) ne transportent jamais d'eau et ont la plus petite taille : {links}.", "Elles sont fermées ou inutilisées dans cette simulation. Si elles servent en secours, marquez-les « ne pas modifier »."),
    },
    "pump_suction": {
        "en": ("Negative pressure at the pump suction: {nodes}.", "Check that the pump can suck this high (NPSH)."),
        "fr": ("Pression négative à l'aspiration de la pompe : {nodes}.", "Vérifiez que la pompe peut aspirer dans ces conditions (NPSH)."),
    },
    "tank_drains": {
        "en": ("Tank {node} ends {drop:.1f} m lower than it started.", "Day after day it would run empty. Check the inflow in EPANET."),
        "fr": ("Le réservoir {node} finit {drop:.1f} m plus bas qu'au départ.", "Jour après jour, il se viderait. Vérifiez l'apport dans EPANET."),
    },
    "stopped_early": {
        "en": ("You stopped the search early.", "This design respects the rules shown above, but smaller pipes may exist."),
        "fr": ("Vous avez arrêté la recherche.", "Ce résultat respecte les règles affichées, mais des conduites plus petites sont peut-être possibles."),
    },
    "time_budget": {
        "en": ("The network is large, so the search for smaller pipes was limited in time.", "The design was fully checked. Smaller pipes may still exist."),
        "fr": ("Le réseau est grand : la recherche de conduites plus petites a été limitée en temps.", "Le résultat a été entièrement vérifié. Des conduites plus petites sont peut-être encore possibles."),
    },
    # ------------------------------------------------------------ saving
    "save_denied": {
        "en": ("Windows does not allow saving here: {name}.", "Close the file if it is open elsewhere, or choose another folder such as Documents."),
        "fr": ("Windows ne permet pas d'enregistrer ici : {name}.", "Fermez le fichier s'il est ouvert ailleurs, ou choisissez un autre dossier comme Documents."),
    },
    "save_mismatch": {
        "en": ("The saved file does not give the same results as the calculation.", "Do not use it. Difference: {difference:.2f} m."),
        "fr": ("Le fichier enregistré ne donne pas les mêmes résultats que le calcul.", "Ne l'utilisez pas. Écart : {difference:.2f} m."),
    },
    "stopped_nothing": {
        "en": ("Stopped before a first solution was found.", "Your rules are kept. Start again whenever you want."),
        "fr": ("Arrêté avant d'avoir trouvé une première solution.", "Vos règles sont gardées. Relancez quand vous voulez."),
    },
    "out_of_memory": {
        "en": ("This network needs more memory than this computer has free.", "Close other programs, or shorten the simulated duration in EPANET, then try again."),
        "fr": ("Ce réseau demande plus de mémoire que cet ordinateur n'en a de libre.", "Fermez d'autres programmes, ou réduisez la durée simulée dans EPANET, puis recommencez."),
    },
    "unexpected": {
        "en": ("Something unexpected happened. Your file was not changed.", "Technical details were saved to: {log}"),
        "fr": ("Un problème inattendu est survenu. Votre fichier n'a pas été modifié.", "Les détails techniques sont enregistrés ici : {log}"),
    },
}
