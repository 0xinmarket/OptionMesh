# OptionMesh — Guide client Windows x64

Guide de la bêta Windows. OptionMesh démarre sans activation. Windows peut
afficher un avertissement ou bloquer cette bêta non signée.

## Installation et premier démarrage

Ce paquet cible Windows x64. Le PC de référence testé dispose de 32 Go de
RAM : ce n'est ni un minimum matériel démontré ni une certification sur 16 Go
ou une journée entière. Internet est nécessaire pour recevoir de nouvelles
données. Le moteur est embarqué : aucune installation personnelle de Python,
Node.js ou d'un navigateur externe n'est nécessaire.

1. Télécharger **OptionMesh-Windows-x64.exe** depuis le site d’OptionMesh.
2. Pour vérifier le fichier, comparer son empreinte SHA-256 à celle fournie pour cette version.
3. Si OptionMesh est ouvert, sauvegarder son travail et fermer le logiciel normalement. Ouvrir l’installateur téléchargé.
4. L’installateur installe OptionMesh pour le compte Windows courant puis ouvre le terminal.
   Les raccourcis du Bureau et du menu Démarrer permettent de le rouvrir. Hors connexion, Academy et les données locales restent accessibles.

Lire les conditions dans **About & License**. La licence et les notices
sont également prévues dans `resources/distribution` du répertoire installé.

## Préférences et Academy

Un nouveau profil Windows commence à **0 %**, sans notes ni leçons terminées.
Un profil existant retrouve sa progression ; une mise à jour n'est pas une
création de profil. Les données locales sont propres à cet utilisateur Windows.
Aucun compte multiple OptionMesh ni synchronisation cloud n'est promis.

## Mise à jour, désinstallation et réinstallation

La flèche en bas de la navigation affiche la version bêta disponible.
Consulter les nouveautés, puis choisir **Download installer**.
Sauvegarder ses brouillons Academy avant de fermer OptionMesh normalement et
de lancer l’installateur.

1. Noter la version, conserver l'ancien installateur et son manifeste.
2. Fermer normalement et attendre l'arrêt du moteur avant de copier ses données.
   Ne pas copier une base SQLite ouverte sans ses fichiers associés.
3. Faire une sauvegarde cohérente du profil hors de l'installation. Elle est
   privée : ne pas l'envoyer au support. Si l'emplacement ou la cohérence est
   incertain, demander la procédure avant toute restauration.
4. Installer le paquet vérifié avec le même utilisateur Windows, relancer puis
   contrôler préférences, notes et progression.

Pour désinstaller : fermer normalement, attendre l'arrêt, puis utiliser
**Paramètres Windows → Applications → OptionMesh Terminal**. L'application et
ses raccourcis sont retirés, pas le profil. Réinstaller ne remet donc pas une
progression existante à zéro. Ne pas supprimer le profil pour réparer un historique.

## Dépannage et retour arrière non destructif

Si les données en direct sont indisponibles, vérifier la connexion. Un défaut
du moteur local est signalé séparément et offre un nouvel essai. Si Windows
affiche un avertissement, vérifier la source de téléchargement et l’empreinte
du fichier sur la page de la version.

Après interruption, relancer normalement une fois et conserver le message si
l'échec persiste. Ne supprimer aucune donnée. Préserver l'état courant avant
un retour arrière ; ne pas installer arbitrairement une ancienne version sur
un stockage potentiellement migré. Tester la restauration sur une copie et ne
restaurer que les fichiers compatibles concernés. Ne jamais recopier un ancien
cache entier sur les observations collectées depuis la sauvegarde.

## Fraîcheur, couverture et limites connues

- Choisir module, sous-jacent, RAW/AGGREGATED et sources. Une lecture rapide ne
  prouve pas la fraîcheur : vérifier le timestamp du marché et les diagnostics.
- Les seuils existants restent applicables : `LIVE` jusqu'à 120 secondes,
  `DELAYED` ensuite et `LAST AVAILABLE` au-delà de 600 secondes lorsque ces états
  s'appliquent. Un dernier résultat conservé garde sa date d'observation réelle.
- À quinze secondes d'attente externe, explication et navigation doivent rester
  disponibles. Une attente indéfinie sans diagnostic est un incident à signaler.
- Fraîcheur, historique et complétude des champs sont différents. Une absence
  n'est pas zéro ; les totaux partiels restent identifiés.
- Observations multivenues par défaut ; un historique Delta ou OKX sélectionné
  reste monovenue. Les trous ne sont pas comblés artificiellement.
- Vol-of-Vol exige 20 observations consécutives, Regime 60, Rank et percentile
  annuels 252 sessions quotidiennes distinctes compatibles. Les percentiles de
  cohorte ne sont pas des percentiles historiques annuels.
- Le dernier contrôle VI à froid a observé une donnée fraîche après **48,6 s** :
  observation ponctuelle, pas une garantie ou un engagement contractuel.
- Une probabilité risque-neutre n'est pas une prévision ; les expositions sous
  hypothèse de position ne sont pas des positions dealers observées.
- Le skew 25Δ distingue sélection exacte, interpolation et approximation ;
  les détails indiquent les deltas effectivement utilisés. Les méthodes
  historiques différentes ne sont pas raccordées silencieusement.
- Les conversions suivent la convention produit USD = USDT = USDC = 1 ;
  il ne s'agit pas d'une garantie économique de parité. Les primes en BTC/ETH
  nécessitent toujours une conversion sous-jacente vérifiable.
- VPIN n'est pas livré. Effacer le cache ne crée pas l'historique absent.

## Fiche de support — à expurger avant envoi

Utiliser le canal communiqué avec le produit ; aucun destinataire n'est inventé ici.

- Version et identifiant du manifeste :
- Windows, RAM, zoom applicatif et mise à l'échelle Windows :
- Module, panneau, sous-jacent, échéance, RAW/AGGREGATED et sources :
- Heure, fuseau et timestamp du marché affiché :
- Étapes minimales, résultat attendu/observé et message exact :
- Fréquence, premier chargement ou retour avec cache :
- Capture expurgée / court extrait de journal pertinent, si nécessaire :

Les journaux tournants sont dans le sous-dossier `logs` du profil. Vérifier les
pièces jointes même lorsqu'une expurgation automatique existe. **Ne jamais envoyer**
clé, activation, mot de passe, en-tête d'authentification, notes personnelles,
profil ou cache complet. Ne pas effacer les données avant diagnostic.

## Notes de remise et statut

La référence inclut les corrections ciblées de fraîcheur VI au démarrage à
froid et le retrait AEVO du seed. Les contrôles VI/0DTE ont préservé les survols
à l'abscisse exacte ; une absence reste `—`. Les preuves historiques ne
qualifient pas globalement le prochain paquet.

La version signée est soumise à la réception Windows, à la validation des notices
et à l’autorisation de publication.
