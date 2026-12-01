# Projet 15 · V2 (simulation + agent IA)

La V2 ajoute trois services à OLGA. Tout démarre avec la même commande qu'avant :

```bash
bash demarrer.sh
```

## Ce qui tourne

| Service | Rôle | Où |
|---|---|---|
| `designer` | OLGA Designer + l'appli **Missions** | `https://<codespace>-8080.app.github.dev/missions/` |
| `passerelle` | Robot simulé + agent IA, branchés sur l'API OLGA | conteneur `passerelle` (pas d'interface) |
| `ollama` | Modèle d'IA local `qwen2.5:1.5b` (gratuit, sans clé) | conteneur `ollama` |

## Le déroulé d'une ronde

1. **Superviseur** (appli Missions → *Nouvelle mission*) : choisit la zone, le robot, le créneau et les points à contrôler.
2. **Robot simulé** (passerelle) : après environ 10 s, il renvoie le rapport (température, observations, anomalie, photo de caméra simulée).
3. **Agent IA** (passerelle + Ollama) : il lit le rapport et propose un niveau d'alerte (RAS, À surveiller, Critique), un résumé et une action. Si l'IA ne répond pas, des règles simples prennent le relais pour ne pas bloquer la mission.
4. **Superviseur** (appli Missions → *Mes tâches*) : il valide, ignore l'alerte ou déclenche une intervention. Une alerte **Critique** affiche un bandeau rouge et une notification.
5. La mission est enregistrée dans la collection *Missions d'inspection*, et l'onglet *Suivi* montre l'avancement de toutes les missions.

Le démonstrateur « robot et fleur » marche de la même façon : le robot simulé renvoie la photo et sa position.

## Qui fait quoi (inventaires créés au premier démarrage)

| Inventaire | Workflow | Superviseur | Robot | Agent IA |
|---|---|---|---|---|
| `P15-RONDE` | `ronde_inspection` | `test@olga.com` | `robot.simule@projet15.local` | `agent.ia@projet15.local` |
| `P15-FLEUR` | `robot_fleur` | `test@olga.com` | `robot.simule@projet15.local` | — |

Pour ajouter un superviseur, modifiez `SUPERVISEURS` dans `docker-compose.yml` (emails séparés par des virgules). Cette valeur ne sert qu'à la création des inventaires : si un inventaire existe déjà, ajoutez l'email dans son champ `groupes.Superviseur` (Firestore, collection `codes_inventaire`).

## Commandes utiles

```bash
docker compose logs -f passerelle      # voir le robot et l'IA travailler
docker compose restart passerelle      # relancer la passerelle
docker exec ollama ollama list         # vérifier que le modèle est téléchargé
```

## Passer à la V3 (vrai robot)

Seule la fonction `rapport_robot()` de `passerelle/passerelle.py` change : au lieu d'inventer le rapport, elle envoie la mission au robot Unitree (SDK) et renvoie ses vraies mesures et sa vraie photo. Le reste (OLGA, appli Missions, agent IA) ne bouge pas.
