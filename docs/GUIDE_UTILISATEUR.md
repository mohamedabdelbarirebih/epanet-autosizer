# EPANET Auto-Sizer : guide du débutant

[English version](USER_GUIDE.md)

EPANET Auto-Sizer choisit la taille des conduites d’un réseau d’eau que vous avez dessiné dans EPANET 2.2. Vous lui donnez le réseau et quelques limites. Il choisit un diamètre et une classe de pression pour chaque conduite, puis vous donne un nouveau fichier EPANET.

## Les mots à connaître

| Mot | Ce qu’il veut dire |
| --- | --- |
| Nœud | Un point où des conduites se rejoignent ou où l’eau est consommée |
| Demande | L’eau consommée à un nœud, par exemple en litres par seconde (L/s) |
| DN | La taille nominale d’une conduite en mm. Un DN plus grand transporte plus d’eau |
| PN | La pression que la conduite peut supporter, en bar. Une conduite PN10 est faite pour 10 bar |
| Pression en mètres (m) | La façon dont EPANET affiche la pression. 10 m valent environ 1 bar |
| Vitesse | La vitesse de l’eau dans la conduite, en mètres par seconde (m/s) |
| Règles | Les limites que votre réseau doit respecter : une pression minimale et une vitesse maximale |

## Avant de commencer

Il vous faut un ordinateur Windows avec EPANET 2.2 installé. Pour dimensionner votre propre réseau, dessinez-le d’abord dans EPANET et vérifiez qu’il contient :

- une source d’eau (une bâche ou un réservoir) avec son niveau d’eau
- l’altitude du terrain à chaque nœud
- la demande de chaque nœud **à l’heure de pointe**, ou la moyenne de la journée avec une courbe horaire
- la longueur réelle de chaque conduite

Vous pouvez mettre n’importe quel diamètre pour l’instant, par exemple 100 mm. L’outil le remplacera.

Pas encore de réseau ? Vous pouvez quand même faire l’exercice plus bas.

## Installer l’outil

Vous n’avez pas besoin d’un mot de passe administrateur.

1. Téléchargez `EPANET-AutoSizer-Setup.exe` depuis la [dernière version](https://github.com/mohamedabdelbarirebih/epanet-autosizer/releases/latest), puis double-cliquez dessus.
2. Windows peut afficher un message bleu « Windows a protégé votre ordinateur », car l’outil est nouveau. Si vous faites confiance à la personne qui vous a envoyé le fichier, cliquez sur **Informations complémentaires**, puis sur **Exécuter quand même**.
3. Choisissez français ou anglais.
4. Laissez **Démarrer avec Windows** coché, pour que le bouton apparaisse à côté d’EPANET. Cliquez sur **Suivant**, puis sur **Installer**.
5. Cliquez sur **Terminer**. L’outil s’ouvre.

Pour mettre l’outil à jour, lancez le nouveau fichier d’installation, sans supprimer l’ancienne version. Pour le supprimer, ouvrez les Paramètres de Windows, puis Applications, et désinstallez **EPANET Auto-Sizer**. Vos réseaux ne sont pas touchés.

## S’entraîner avec l’exemple intégré

Cet exercice utilise un petit réseau d’exemple. Vous ne pouvez donc rien abîmer.

1. Ouvrez EPANET 2.2. Un petit bouton **Dimensionner** (en anglais : **Auto-Size**) apparaît en haut à droite de sa fenêtre.
2. Cliquez dessus, ou appuyez sur **Ctrl+Shift+S**. La fenêtre de l’outil s’ouvre. En haut à droite, choisissez **FR**.
3. Cliquez sur **Essayer avec un exemple**.
4. Cliquez sur **Suivant : les règles**, puis sur **Dimensionner**.
5. Cliquez sur l’onglet **Carte**.

Vous devez voir **Toutes les règles sont respectées**, une pression la plus basse de 33,4 m, une vitesse la plus haute de 1,48 m/s et cette carte :

![Fenêtre du résultat avec la carte du réseau d’exemple : une grande conduite part de la bâche et des conduites plus petites atteignent les nœuds éloignés](images/map_fr.png)

Les lignes épaisses sont les grandes conduites. Pointez une conduite ou un nœud pour voir ses valeurs.

## Dimensionner votre réseau

L’outil a trois étapes, affichées en haut de la fenêtre : Réseau, Règles et Résultat.

### Étape 1 : Réseau

**Enregistrez d’abord votre projet dans EPANET.** L’outil lit le fichier sur votre disque : il ne voit pas les changements non enregistrés. Cliquez ensuite sur **Dimensionner** dans EPANET. Si ce n’est pas le bon réseau, cliquez sur **Ouvrir un autre**.

L’outil vérifie le réseau et affiche ce qu’il trouve. Les points en rouge doivent être corrigés dans EPANET : enregistrez, puis cliquez sur **Recharger**. Si rien n’est rouge, cliquez sur **Suivant : les règles**.

### Étape 2 : Règles

Les numéros ci-dessous correspondent aux ronds rouges de l’image.

![Page Règles avec cinq repères : 1 règles toutes prêtes, 2 limites, 3 ce que la source peut donner, 4 vérification incendie, 5 Dimensionner](images/rules_fr.png)

1. **Choisissez Ville, Village ou Ville + incendie.** Les limites se remplissent toutes seules. Aidez-vous du tableau plus bas.
2. **Vérifiez les limites.** Changez une valeur seulement si votre projet ou les règles locales le demandent.
3. **Lisez ce que votre source peut donner.** Si cette ligne est rouge, aucun diamètre ne peut atteindre votre pression. Relevez la source dans EPANET, ou cliquez sur le bouton qui propose une valeur plus basse.
4. **Vérifier un incendie :** seulement si le réseau a des poteaux d’incendie. L’outil propose les nœuds les plus défavorables ; cliquez sur le bouton à côté de **Poteaux d’incendie** pour choisir les vôtres.
5. **Cliquez sur Dimensionner.** La plupart des réseaux prennent quelques secondes, les très grands quelques minutes.

| Choix | Pour quel réseau | Vitesse max | Pression min | Plus petit DN |
| --- | --- | --- | --- | --- |
| Ville | Eau potable en ville. Commencez par celui-ci si vous hésitez | 1,5 m/s | 20 m | 63 mm |
| Village | Villages alimentés par gravité | 1,8 m/s | 10 m | 50 mm |
| Ville + incendie | Réseaux avec poteaux d’incendie | 2,0 m/s | 20 m, ou 10 m pendant un incendie | 90 mm |

### Étape 3 : Résultat

![Page Résultat avec quatre repères : 1 verdict, 2 chiffres principaux, 3 onglets, 4 Enregistrer et ouvrir dans EPANET](images/result_fr.png)

1. **Le verdict.** Vert : toutes les règles sont respectées. Rouge : au moins une ne l’est pas.
2. **Les chiffres principaux,** avec votre règle en dessous.
3. **Les onglets.** Commencez par **À lire** : il liste les points à vérifier. **Conduites** donne la nouvelle taille de chaque conduite. DN160 PN6 veut dire une conduite de 160 mm faite pour 6 bar.
4. **Enregistrer et ouvrir dans EPANET.** Le résultat est enregistré à côté de votre fichier, avec un nom qui se termine par `_sized`. Votre fichier d’origine n’est pas modifié.

Dans EPANET, lancez la simulation (menu Project, puis Run Analysis) et regardez vous-même les pressions et les vitesses.

## Quand une règle ne peut pas être respectée

Certains réseaux ne peuvent pas atteindre les limites, quel que soit le diamètre. L’outil montre alors la solution la plus proche, la raison, et souvent un bouton pour recommencer avec une valeur possible. Ne construisez pas à partir d’un résultat rouge.

![Résultat rouge : 8 nœuds restent sous 60 m car la source est trop basse, avec un bouton Recommencer avec 41 m](images/red_result_fr.png)

| Ce que dit l’outil | Ce que cela veut dire | Que faire |
| --- | --- | --- |
| Des nœuds restent sous le minimum | La source ou la pompe est trop faible | Relevez la source, ajoutez une pompe ou acceptez une pression plus basse |
| Des conduites dépassent la vitesse maximale | Même la plus grande conduite ne suffit pas, ou une pompe, une vanne ou un réservoir impose le débit | Vérifiez les demandes, les pompes, les vannes et les réservoirs |
| Des conduites subissent plus de pression que leur classe ne permet | Aucune conduite de cette taille n’est assez résistante | Ajoutez un réducteur de pression, ou prenez un catalogue avec un PN plus élevé |
| Un réservoir se vide | Il est trop petit ou se remplit trop lentement | Augmentez son volume ou son apport |
| Des nœuds ne sont pas reliés | Deux conduites semblent jointes sur la carte mais ne le sont pas | Reliez-les dans EPANET |
| Pression négative | La conduite passe par un point trop haut | Changez le tracé ou relevez la source |
| Vitesse faible | L’eau peut rester trop longtemps dans une conduite | Simple conseil. Prévoyez des purges |

## Si quelque chose ne va pas

- **Pas de bouton Dimensionner :** cliquez sur la fenêtre d’EPANET. S’il n’apparaît toujours pas, ouvrez le menu Démarrer et cliquez sur **EPANET Auto-Sizer - Bouton à côté d’EPANET**.
- **La fenêtre s’ouvre sans votre réseau :** enregistrez le projet dans EPANET, puis cliquez sur **Ouvrir un réseau** et choisissez le fichier.
- **Ce fichier ne peut pas être utilisé :** lisez le message. Il dit quelle partie du fichier est fausse et quoi faire.

## Utiliser les conduites de votre fournisseur

L’outil commence avec un catalogue de 271 conduites PE100. Pour en utiliser un autre, ouvrez **Plus de réglages** sur la page Règles, puis choisissez **Mon catalogue (CSV)** dans la liste **Catalogue**. Le fichier CSV doit avoir les colonnes `dn_mm`, `pn` et `inner_diameter_mm`. Pour obtenir un modèle à remplir, cliquez sur **Ouvrir le Studio** sur la page Résultat. Dans le Studio, ouvrez **2. Règles**, puis **Plus de réglages**, et cliquez sur **Télécharger ce catalogue (.csv)**.

## Dernières vérifications avant d’utiliser le résultat

L’outil vous aide à calculer. Il ne remplace pas l’avis d’un ingénieur.

- [ ] Les demandes sont celles de l’heure de pointe
- [ ] Le résultat indique **Toutes les règles sont respectées**
- [ ] Vous avez lu tous les points de l’onglet **À lire**
- [ ] Vous avez vérifié vous-même les vannes et les pompes, car l’outil ne les dimensionne pas
- [ ] Un ingénieur qualifié a vérifié le projet avant tout achat ou tous travaux

## Contact

EPANET Auto-Sizer est réalisé par **Mohamed Abdelbari Rebih**.

- E-mail : [mohamedabdelbarirebih@gmail.com](mailto:mohamedabdelbarirebih@gmail.com)
- LinkedIn : [linkedin.com/in/mohamedabdelbarirebih](https://www.linkedin.com/in/mohamedabdelbarirebih)
