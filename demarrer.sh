#!/bin/bash
# Lance OLGA + la V2 (appli Missions, passerelle, IA) et attend que tout soit pret.
cd "$(dirname "$0")"
if [ ! -s config/apiKey.json ]; then
  echo "Il manque config/apiKey.json (cle de service Firebase)."; exit 1
fi

# Codespace : apres un redemarrage, Docker peut se lancer avant containerd.
# Il ne voit alors plus ses images et veut tout retelecharger (disque plein).
# Dans ce cas, on le relance sur le bon stockage, sans rien supprimer.
relancer_docker() {
  echo "Relance de Docker sur le bon stockage d'images..."
  sudo mkdir -p /etc/docker
  echo '{ "containerd": "/run/containerd/containerd.sock" }' | sudo tee /etc/docker/daemon.json >/dev/null
  sudo pkill -x dockerd; sleep 6
  (sudo nohup dockerd --dns 168.63.129.16 > /tmp/dockerd.log 2>&1 &)
  for i in $(seq 1 30); do docker info >/dev/null 2>&1 && return 0; sleep 2; done
  echo "Docker ne repond pas. Voir /tmp/dockerd.log"; exit 1
}
if ! docker info >/dev/null 2>&1; then
  relancer_docker
elif [ -z "$(docker image ls -q 2>/dev/null)" ] && sudo ctr -n moby images ls -q 2>/dev/null | grep -q .; then
  relancer_docker
fi

DEBUT=$(date -u +%Y-%m-%dT%H:%M:%S)
docker compose up -d --build
echo "Demarrage de l'API (1 a 3 minutes)..."
for i in $(seq 1 90); do
  if curl -sf -o /dev/null http://localhost:9091/getWorkflowsMin \
     || docker compose logs --since "$DEBUT" api 2>/dev/null | grep -q "Started BackendApplication"; then
    gh codespace ports visibility 8080:public -c "$CODESPACE_NAME" >/dev/null 2>&1 || true
    echo "OLGA est pret : https://${CODESPACE_NAME}-8080.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
    echo "Appli Missions : https://${CODESPACE_NAME}-8080.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}/missions/"
    exit 0
  fi
  sleep 4
done
echo "L'API n'a pas demarre. Voir : docker compose logs api --tail=50"; exit 1
