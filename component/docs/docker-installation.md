# Install docker

Set up Docker's apt repository.

```
## Add Docker's official GPG key:
sudo apt update
sudo apt install ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

# Add the repository to Apt sources:
sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt update
```
Install the Docker packages.
```
sudo apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```
The Docker service starts automatically after installation. To verify that Docker is running, use:
```
sudo systemctl status docker
```
Verify that the installation is successful by running the hello-world image:
```
sudo docker run hello-world
```
This command downloads and runs the latest hello-world image. If the installation is successful, it will print several messages, including
```
Hello from Docker!
This message shows that your installation appears to be working correctly.
```
Add your user to the docker group
```
sudo usermod -aG docker $USER
```
Activate the changes to groups
```
newgrp docker
```
Verify that we can run docker commands without sudo
```
docker run hello-world
```

## References
- https://docs.docker.com/engine/install/ubuntu/#install-using-the-repository
- https://docs.docker.com/engine/storage/volumes
- https://docs.docker.com/reference/cli/docker/container/exec

