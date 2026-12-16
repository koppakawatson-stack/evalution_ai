# Hardening the Untrusted Sandbox with gVisor (`runsc`) on Linux

While standard Docker containers with `--network none`, `--read-only`, `--cap-drop=ALL`, and `--user 10001:10001` isolate processes via Linux namespaces and cgroups, they still share the host Linux kernel syscall surface. In production Linux VMs, switch the sandbox runtime to **gVisor (`runsc`)** to intercept application syscalls in a user-space kernel.

## 1. Install `runsc` on Ubuntu / Debian Linux VM
```bash
sudo apt-get update && sudo apt-get install -y apt-transport-https ca-certificates curl gnupg
curl -fsSL https://gvisor.dev/archive.key | sudo gpg --dearmor -o /usr/share/keyrings/gvisor-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/gvisor-archive-keyring.gpg] https://storage.googleapis.com/gvisor/releases release main" \
  | sudo tee /etc/apt/sources.list.d/gvisor.list > /dev/null
sudo apt-get update && sudo apt-get install -y runsc
```

## 2. Register `runsc` with Docker Daemon
Configure `/etc/docker/daemon.json`:
```json
{
  "runtimes": {
    "runsc": {
      "path": "/usr/bin/runsc",
      "runtimeArgs": [
        "--network=none",
        "--platform=systrap"
      ]
    }
  }
}
```
Reload Docker:
```bash
sudo systemctl restart docker
```

## 3. Enable in the Orchestrator
Instantiate `SandboxDriver(runtime="runsc")` or configure `SANDBOX_DOCKER_RUNTIME=runsc` in `.env` so `build_docker_command()` emits:
```bash
docker run --rm --runtime=runsc --network none --read-only --user 10001:10001 ...
```

## 4. Verify Isolation
```bash
docker run --rm --runtime=runsc --network none evaluator-sandbox:pinned uname -a
```
*(For high-security multi-tenant scaling beyond gVisor, replace `SandboxDriver` with Firecracker microVMs.)*
