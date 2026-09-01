### Ajuste de Rede (Kube-OVN)
Corrigimos o erro onde o nó não encontrava a interface de rede porque o nome mudou de ens18 para enp6s18.

Comando de Edição: kubectl edit ds -n kube-system kube-ovn-cni

Alteração: No argumento --iface, adicionamos ,enp6s18.

No Editor (vi): Apertamos Esc, digitamos :wq e Enter para salvar.

### Organização do Cluster
Movemos os "cérebros" (controladores) para o seu nó de gerenciamento (ka6s-dev-cp) para liberar os workers para o tráfego 5G.

Liberar o CP: kubectl taint nodes ka6s-dev-cp node-role.kubernetes.io/control-plane:NoSchedule-

Mover pods: Usamos kubectl patch deployment para o kube-ovn-controller e o local-path-provisioner.

### Ajuste de Storage (MySQL e Logs)
Resolvemos o erro de corrupção do InnoDB e garantimos que os volumes fossem criados automaticamente no worker wk00.

Limpeza: helm uninstall oai-core -n oai e kubectl delete pvc -n oai --all.

Correção do Volume de Logs: Como o Helm não criou o disco compartilhado, forçamos a criação manual para destravar a UPF:

````
kubectl apply -f - <<EOF
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: cn5g-pvc
  namespace: oai
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: local-path
  resources: { requests: { storage: 1Gi } }
EOF
````

kubectl apply -f - <<EOF
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: cn5g-pvc
  namespace: tp-net
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: local-path
  resources: { requests: { storage: 1Gi } }
EOF


### Deploy Final do Core (Helm)
Usamos o caminho correto que você indicou para os charts e forçamos o uso do seu provisionador de disco.

Instalação:

````
# Desinstala o Core
helm uninstall oai-core -n oai --ignore-not-found

# Remove todos os discos (PVCs) para o MySQL nascer do zero e sem erro de InnoDB
kubectl delete pvc --all -n oai

# Opcional: Limpeza física no worker wk00 (se quiser garantir 100% de limpeza)
# Limpa a pasta onde o provisionador guarda os dados reais
ssh k8s-admin@10.10.61.213 "sudo rm -rf /opt/local-path-provisioner/*"

helm install oai-core core-helm-charts/oai-5g-core/oai-5g-basic/ \
  --namespace oai --create-namespace \
  -f core-helm-charts/oai-5g-core/oai-5g-basic/values.yaml
````


### Namespcae tp-net

helm uninstall oai-core -n tp-net --ignore-not-found
kubectl delete pvc --all -n tp-net

kubectl apply -f - <<EOF
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: cn5g-pvc
  namespace: tp-net
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: local-path
  resources: { requests: { storage: 1Gi } }
EOF

sleep 3
helm install oai-core core-helm-charts/oai-5g-core/oai-5g-basic/ -n tp-net -f core-helm-charts/oai-5g-core/oai-5g-basic/values.yaml --set global.waitForNRF=true
sleep 5
watch kubectl get pods -n tp-net 


&& sleep 5 && helm install mininet gnb-mininet-core/ -n tp-net && sleep 10 && POD_MININET=$(kubectl get pods -n tp-net -l app=mininet -o jsonpath='{.items[0].metadata.name}') && kubectl exec -it $POD_MININET -n tp-net -- bash
POD_MININET=$(kubectl get pods -n tp-net -l app=mininet -o jsonpath='{.items[0].metadata.name}')
kubectl exec -it $POD_MININET -n tp-net -- bash
kubectl exec -n tp-net $POD_MININET -- sysctl -w net.ipv4.ip_forward=1
kubectl describe pod $POD_MININET -n tp-net
kubectl logs $POD_MININET -n tp-net


kubectl exec -it $(kubectl get pods -n tp-net -l app.kubernetes.io/name=oai-upf -o name) -n tp-net -- sh
ip route add 10.0.1.0/24 via 172.21.8.200
ip route add 10.0.3.0/24 via 172.21.8.200

kubectl exec -it $(kubectl get pods -n tp-net -l app.kubernetes.io/name=oai-amf -o name) -n tp-net -c network-tools -- sh 

export POD-AMF=$(kubectl get pods -n tp-net -l app.kubernetes.io/name=oai-amf -o name) -n tp-net -c network-tools -- sh 

ip route add 10.0.1.0/24 via 172.21.6.200
ip route add 10.0.2.0/24 via 172.21.6.200
tcpdump -i n2 -n

ping 172.21.6.94
ping 172.21.8.95

sudo rm -rf /mnt/data/mysql/*
sudo rm -r /mnt/data/mysql
sudo mkdir -p /mnt/data/mysql
sudo rm -rf /mnt/data/mysql/*

# Ajuste de permissão para o container (MySQL user)
sudo chown -R 999:999 /mnt/data/mysql
sudo chmod -R 750 /mnt/data/mysql

# Instala o Core 5G
helm install oai-core core-helm-charts/oai-5g-core/oai-5g-basic/ \
  -n tp-net \
  -f core-helm-charts/oai-5g-core/oai-5g-basic/values.yaml \
  --set mysql.persistence.storageClass="manual-storage" \
  --set mysql.persistence.existingClaim="oai-core-mysql" \
  --set global.waitForNRF=true
