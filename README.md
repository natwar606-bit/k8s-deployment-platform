# Kubernetes Application Deployment Platform

A hands-on DevOps project that deploys a containerized Flask application on a **K3s (lightweight Kubernetes) cluster running on AWS EC2**. It covers the full application lifecycle on Kubernetes: building an image, running replicated Pods, exposing the app through an Ingress, externalizing configuration and secrets, persisting data, health checks, zero-downtime updates, and rollbacks, all while keeping cloud cost low. The project is then extended with a **Helm chart** and **ArgoCD**, so deployments are driven by Git (GitOps).

---

## Table of Contents

1. [Architecture](#architecture)
2. [Tech Stack](#tech-stack)
3. [Concepts Demonstrated](#concepts-demonstrated)
4. [Repository Structure](#repository-structure)
5. [Prerequisites](#prerequisites)
6. [Setup Guide](#setup-guide)
7. [Verification](#verification)
8. [Day-2 Operations](#day-2-operations)
9. [GitOps with Helm and ArgoCD](#gitops-with-helm-and-argocd)
10. [Cost Management](#cost-management)
11. [Security Notes](#security-notes)
12. [Known Limitations and Future Improvements](#known-limitations-and-future-improvements)
13. [Cleanup](#cleanup)
14. [Author](#author)

---

## Architecture

```mermaid
flowchart LR
    U["User / Browser"] -->|"HTTP :80"| T["Traefik Ingress Controller"]
    T -->|"Ingress rule: path /"| S["Service: web-app-service (port 80)"]
    S --> P1["Pod 1: Flask app (port 5000)"]
    S --> P2["Pod 2: Flask app (port 5000)"]
    CM[("ConfigMap: web-app-config")] -.->|"env vars"| P1
    CM -.->|"env vars"| P2
    SE[("Secret: web-app-secret")] -.->|"env var"| P1
    SE -.->|"env var"| P2
    P1 --- V[("PVC: web-app-pvc mounted at /data")]
    P2 --- V
```

**Traffic flow:** Internet → AWS Security Group (port 80) → Traefik (bundled with K3s) → Ingress rule → Service → one of two Pods.

**Controller chain:** Deployment → ReplicaSet → Pods. The ReplicaSet keeps the Pod count at the desired value, which is what enables self-healing.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Cloud | AWS EC2 (Ubuntu Server 24.04 LTS, `c7i-flex.large`, 20 GB gp3), Mumbai region |
| Orchestration | K3s (single-node Kubernetes), containerd |
| Ingress | Traefik (ships with K3s) |
| Storage | K3s `local-path` provisioner (PersistentVolumeClaim) |
| Application | Python 3.12, Flask 3.0.3 |
| Containerization | Docker |
| Image registry | Docker Hub |
| Packaging | Helm 3 |
| GitOps | ArgoCD |
| Source control | Git, GitHub |

---

## Concepts Demonstrated

| Concept | Manifest / File | What it shows |
|---|---|---|
| Deployment, ReplicaSet, Pods | `deployment.yaml` | Declarative desired state, 2 replicas |
| Service (ClusterIP) | `service.yaml` | Stable internal address and load balancing across Pods |
| Ingress (Traefik) | `ingress.yaml` | External HTTP access on port 80 |
| ConfigMap | `configmap.yaml` | Configuration kept separate from the image |
| Secret | created via `kubectl` | Sensitive values kept out of Git |
| PersistentVolumeClaim | `pvc.yaml` | Data that survives Pod deletion |
| Liveness and readiness probes | `deployment.yaml` | Automatic restart and traffic gating |
| Rolling update | `kubectl rollout` | Pod replacement without downtime |
| Rollback | `kubectl rollout undo` | Recovery from a bad release |
| Self-healing | Pod deletion test | ReplicaSet recreates missing Pods |
| Dockerfile layer caching | `app/Dockerfile` | Faster rebuilds when only code changes |
| Helm chart | `helm/web-app/` | Templated manifests with all settings in `values.yaml` |
| GitOps (ArgoCD) | `argocd/application.yaml` | Cluster state is synced automatically from Git |
| Drift correction | ArgoCD self-heal | Manual cluster changes are reverted to the state in Git |

---

## Repository Structure

```
.
├── app/
│   ├── app.py              # Flask application
│   ├── requirements.txt    # Python dependencies (pinned)
│   └── Dockerfile          # Container image definition
├── configmap.yaml          # Application settings (APP_MESSAGE)
├── pvc.yaml                # 1Gi persistent volume claim
├── deployment.yaml         # 2 replicas, probes, env, volume mount
├── service.yaml            # ClusterIP service (80 -> 5000)
├── ingress.yaml            # Traefik ingress rule
├── helm/
│   └── web-app/
│       ├── Chart.yaml      # Chart metadata
│       ├── values.yaml     # Image tag, replicas, config, storage
│       └── templates/      # Deployment, Service, Ingress, ConfigMap, PVC
├── argocd/
│   └── application.yaml    # ArgoCD Application (auto-sync, prune, self-heal)
└── README.md
```

The root-level manifests are the plain `kubectl` version of the deployment. The `helm/` and `argocd/` folders are the GitOps version (see [GitOps with Helm and ArgoCD](#gitops-with-helm-and-argocd)).

The application returns a configurable message and the name of the Pod that served the request, which makes load balancing visible when you send repeated requests.

---

## Prerequisites

- An AWS account with an EC2 key pair (`.pem`) and a Security Group that allows **SSH (22)** and **HTTP (80)**
- An Ubuntu 24.04 EC2 instance with at least 2 vCPU and 4 GB RAM
- A terminal with `ssh` access to the instance
- Git

---

## Setup Guide

All commands run on the EC2 instance unless stated otherwise.

### 1. Connect to the instance

```bash
chmod 400 ~/keys/k3s-key.pem
ssh -i ~/keys/k3s-key.pem ubuntu@<PUBLIC-IP>
```

### 2. Install K3s and configure kubectl

```bash
curl -sfL https://get.k3s.io | sh -

mkdir -p ~/.kube
sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
sudo chown $USER:$USER ~/.kube/config
chmod 600 ~/.kube/config
echo 'export KUBECONFIG=$HOME/.kube/config' >> ~/.bashrc
source ~/.bashrc

kubectl get nodes        # STATUS should be Ready
```

### 3. Install Docker

```bash
sudo apt update
sudo apt install -y docker.io
```

### 4. Clone the repository

```bash
git clone https://github.com/natwar606-bit/k8s-deployment-platform.git
cd k8s-deployment-platform
```

### 5. Build the image and import it into K3s

K3s uses containerd, not Docker, so an image built with Docker must be imported before the cluster can run it. The tag must match the one in `deployment.yaml`.

```bash
cd app
sudo docker build -t flask-k8s-app:v2 .
sudo docker save flask-k8s-app:v2 | sudo k3s ctr images import -
sudo k3s ctr images ls | grep flask-k8s-app
cd ..
```

### 6. Deploy to the cluster

Order matters: the ConfigMap, Secret, and PVC must exist before the Deployment, otherwise Pods stay in a pending or error state.

```bash
kubectl apply -f configmap.yaml
kubectl apply -f pvc.yaml
kubectl create secret generic web-app-secret \
  --from-literal=APP_SECRET="<your-secret-value>"
kubectl apply -f deployment.yaml
kubectl apply -f service.yaml
kubectl apply -f ingress.yaml

kubectl rollout status deployment/web-app
```

The Secret is created from the command line on purpose, so no sensitive value is ever written to a manifest or committed to Git.

---

## Verification

```bash
kubectl get pods                       # 2 Pods, Running, 1/1
kubectl get svc,ingress,pvc            # PVC should be Bound
for i in 1 2 3 4; do curl -s http://localhost; done
```

The responses should show the configured message with **two different Pod names**, which confirms the Service is load balancing. From a browser, open `http://<PUBLIC-IP>`.

---

## Day-2 Operations

### Change configuration without rebuilding the image

Environment variables are read once when a Pod starts, so a restart is required after changing the ConfigMap.

```bash
# edit APP_MESSAGE in configmap.yaml, then:
kubectl apply -f configmap.yaml
kubectl rollout restart deployment/web-app
kubectl rollout status deployment/web-app
```

### Zero-downtime update and rollback

```bash
kubectl rollout history deployment/web-app

# Deploy a non-existent image to simulate a bad release
kubectl set image deployment/web-app flask-app=flask-k8s-app:v3
kubectl get pods        # new Pod fails to pull, old Pods keep serving traffic

# Roll back to the previous working revision
kubectl rollout undo deployment/web-app
kubectl rollout status deployment/web-app
```

During the failed rollout the existing Pods are not removed, so the application stays available.

### Self-healing

```bash
kubectl delete pod <POD-NAME> --wait=false
kubectl get pods        # a replacement Pod is created immediately
kubectl get replicaset
```

### Data persistence

```bash
kubectl exec deploy/web-app -- sh -c 'echo "persisted" > /data/test.txt'
kubectl delete pods -l app=web-app
kubectl rollout status deployment/web-app
kubectl exec deploy/web-app -- cat /data/test.txt
```

The file survives because `/data` is backed by the PersistentVolumeClaim, not the container filesystem.

### Verify the Secret is injected

```bash
kubectl exec deploy/web-app -- printenv APP_SECRET
```

### Shipping a new application version

```bash
cd app
sudo docker build -t flask-k8s-app:v3 .
sudo docker save flask-k8s-app:v3 | sudo k3s ctr images import -
cd ..
kubectl set image deployment/web-app flask-app=flask-k8s-app:v3
kubectl rollout status deployment/web-app
```

---

## GitOps with Helm and ArgoCD

The plain manifests above describe the manual (`kubectl apply`) workflow. This section adds a GitOps workflow for the same application: the manifests are packaged as a **Helm chart**, and **ArgoCD** keeps the cluster in sync with this repository, so Git is the single source of truth.

### Architecture

```mermaid
flowchart LR
    Dev["Developer"] -->|"git push"| GH["GitHub repository (main)"]
    GH -->|"polled every ~3 min"| A["ArgoCD (namespace: argocd)"]
    A -->|"renders Helm chart and syncs"| K["K3s cluster"]
    DH["Docker Hub: natwar74/flask-k8s-app"] -->|"image pull"| K
    K --> P["web-app Pods"]
```

### Manual workflow vs GitOps workflow

| Area | Manual workflow | GitOps workflow |
|---|---|---|
| Image | Built on the server and imported with `k3s ctr` | Built once and pulled from Docker Hub (`natwar74/flask-k8s-app:v2`) |
| Configuration | Values hardcoded in each manifest | Controlled from `helm/web-app/values.yaml` |
| Deployment | `kubectl apply -f` run by hand | ArgoCD syncs automatically from Git |
| Drift | Manual changes stay in the cluster | Self-heal reverts them to the state in Git |
| Rollback | `kubectl rollout undo` | `helm rollback` or `git revert` |

### Helm chart

```
helm/web-app/
├── Chart.yaml
├── values.yaml
└── templates/
    ├── deployment.yaml
    ├── service.yaml
    ├── ingress.yaml
    ├── configmap.yaml
    └── pvc.yaml
```

The main settings in `values.yaml` are `replicaCount`, `image.repository`, `image.tag`, `config` (rendered into the ConfigMap), `persistence.size`, and `ingress.className`. There is intentionally no Secret template: the Secret is created with `kubectl` so that no sensitive value is committed to Git.

### Deploy with ArgoCD

Prerequisites: a running K3s cluster with `kubectl` configured (Setup Guide steps 1 and 2).

```bash
# 1. Build and push the image (from any machine with Docker)
docker login -u <dockerhub-username>
docker build -t natwar74/flask-k8s-app:v2 ./app
docker push natwar74/flask-k8s-app:v2

# 2. (Optional) Validate the chart without a cluster
helm lint helm/web-app
helm template web-app helm/web-app

# 3. Create the Secret (kept out of Git)
kubectl create secret generic web-app-secret \
  --from-literal=APP_SECRET="<your-secret-value>"

# 4. Install ArgoCD
kubectl create namespace argocd
kubectl apply -n argocd --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
kubectl wait --for=condition=Ready pods --all -n argocd --timeout=300s

# 5. Register the application
kubectl apply -f argocd/application.yaml
```

The Application watches the `helm/web-app` path on the `main` branch, with automated sync, `prune`, and `selfHeal` enabled. The Docker Hub repository must be public and the GitHub repository must be readable by ArgoCD (public, or configured with credentials).

### Verification

```bash
kubectl get applications -n argocd     # SYNC STATUS: Synced, HEALTH STATUS: Healthy
kubectl get pods                       # 2 Pods, Running, 1/1
curl http://localhost/
```

### Verified behaviour

- A manual `helm install` of the chart produced the same working application as the plain manifests, and `helm upgrade --set replicaCount=3` scaled it.
- Changing `replicaCount` in `values.yaml` and pushing to GitHub scaled the application automatically through ArgoCD.
- Scaling the Deployment by hand with `kubectl` was reverted by ArgoCD (self-heal), which confirms Git as the source of truth.

### Accessing the ArgoCD UI

```bash
kubectl port-forward svc/argocd-server -n argocd 8080:443
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d; echo
```

Open `https://localhost:8080` and log in as `admin` (the certificate is self-signed, so the browser shows a warning). On a remote server, reach port 8080 through an SSH tunnel rather than exposing the UI to the internet.

---

## Cost Management

The project was designed to run at minimal cost:

- A single EC2 instance, with a Free Tier eligible instance type
- A 20 GB gp3 root volume, and no Elastic IP
- K3s instead of Amazon EKS, to avoid a managed control plane charge
- An AWS Budgets alert configured before launching any resources
- The instance was **stopped** when idle and **terminated** when the project was finished

---

## Security Notes

- SSH access uses a key pair (password login is not used). The private key permissions are set to `400`.
- The Security Group should restrict SSH (22) and HTTP (80) to trusted IP addresses. The demo allowed HTTP broadly for browser testing.
- Secrets are created from the command line and are not stored in the repository.
- The ArgoCD UI should not be left open to the internet. Use `kubectl port-forward` (or an SSH tunnel), or restrict any NodePort rule to your own IP and remove it when finished.
- Kubernetes Secrets are base64 **encoded, not encrypted**. Anyone with cluster access can read them.

---

## Known Limitations and Future Improvements

| Limitation | Planned improvement |
|---|---|
| Single-node cluster, so there is no node-level high availability | Add worker nodes or move to a multi-node or managed cluster |
| `local-path` storage lives on one server's disk, so data is lost if the instance is terminated | Use network-backed storage such as AWS EBS or EFS |
| Kubernetes Secrets are only base64 encoded | Add RBAC restrictions and use AWS Secrets Manager or sealed secrets |
| HTTP only, no TLS | Add HTTPS with cert-manager and a domain name |
| Manual build and deploy | Automate with a CI/CD pipeline (for example Jenkins or GitHub Actions) |
| The Secret is created by hand and is not managed by GitOps | Use Sealed Secrets or the External Secrets Operator |
| The image tag in `values.yaml` is updated manually | Let the CI pipeline (Jenkins) build the image and commit the new tag, so CI feeds ArgoCD (CD) |
| Limited observability | Add Prometheus and Grafana for metrics and dashboards |

---

## Cleanup

To stop all charges when finished:

1. In the AWS Console, open **EC2 → Instances**, select the instance, and choose **Instance state → Terminate instance**.
2. Confirm that **EC2 → Volumes** is empty and that no Elastic IPs exist.
3. Keep the AWS Budgets alert as an ongoing safety net.

To rebuild the environment later, clone this repository and repeat the [Setup Guide](#setup-guide). On the manual path the Docker image must be rebuilt on the new instance; on the GitOps path it is pulled from Docker Hub. In both cases the Secret must be recreated.

---

## Author

**natwar606-bit** · [GitHub](https://github.com/natwar606-bit)

Built as a hands-on project to learn Kubernetes, Docker, and AWS for a DevOps and Cloud Computing career path.
