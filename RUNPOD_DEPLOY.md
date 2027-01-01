# Deploying Qwen Coder to Runpod with Full Tool Support

This setup ensures the LLM model on Runpod has access to **all tools** as tool calls:

## Tools Available

The model can call:
- **File operations**: list_dir, glob, grep, read_file, edit_file, write_file, mkdir, move, copy_path, delete_path
- **Shell commands**: run_bash (git, npm, python, etc.)
- **Testing**: run_tests (auto-detects pytest, unittest, npm test, etc.)
- **Browser automation**: check_page (opens pages in Chromium, captures screenshots)
- **Web search**: web_search, fetch_url (for current facts, documentation)

## Prerequisites

1. Runpod account with GPU quota
2. Docker or Runpod CLI installed locally
3. Git access to this repo

## Deploy Option 1: Push Custom Image to Runpod

### Build and push the Docker image

```bash
# Build the image
docker build -t qwen-coder:latest .

# Tag for Runpod registry (replace YOUR_USERNAME)
docker tag qwen-coder:latest YOUR_RUNPOD_REGISTRY/qwen-coder:latest

# Push to registry
docker push YOUR_RUNPOD_REGISTRY/qwen-coder:latest
```

### Create pod on Runpod

1. Go to [runpod.io](https://runpod.io)
2. Create a new GPU pod
3. Choose "Community Cloud"
4. Under "Container Image", enter your registry path: `YOUR_RUNPOD_REGISTRY/qwen-coder:latest`
5. Set environment variables:
   - `QWEN_PORT=8000`
   - `QWEN_WORKSPACE=/app/workspace`
   - `QWEN_BASE_URL=http://localhost:8080/v1` (or your LLM endpoint)

### Access the pod

Once running:
- Open the pod's public URL
- Connect your local Qwen Coder to point to this pod
- The model will have full tool access

## Deploy Option 2: Use Runpod's Pre-built Templates

Coming soon: template for Runpod marketplace.

## Verify All Tools Are Working

After pod is running, check:

```bash
# List available tools (from CLI on the pod)
curl -H "x-token: YOUR_TOKEN" http://localhost:8000/api/health

# Try a tool call
curl -X POST http://localhost:8000/api/shell \
  -H "x-token: YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"command": "ls -la"}'
```

## Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `QWEN_PORT` | 8000 | Server port |
| `QWEN_WORKSPACE` | /app/workspace | Folder model can touch |
| `QWEN_MAX_STEPS` | 40 | Tool call iterations per turn |
| `QWEN_CTX_CHARS` | 400000 | History budget |
| `QWEN_VERIFY` | on | Run tests after changes |
| `QWEN_CONFINE` | on | Keep changes in workspace only |
| `QWEN_BASE_URL` | http://localhost:8080/v1 | LLM endpoint |
| `QWEN_TOKEN` | (random) | Auth token for web UI |
| `RUNPOD_POD_ID` | (set automatically) | Marks this as pod deployment |

## Troubleshooting

### `check_page` tool not working

The Dockerfile includes Chromium. If it still fails:

```bash
# On the pod, verify Chromium is installed
chromium-browser --version

# Or use google-chrome if available
google-chrome --version
```

### File operations failing

Check workspace permissions:

```bash
# On the pod
ls -la /app/workspace
```

Should be writable by the app user.

### Shell commands failing

Make sure git, npm, python are on the PATH:

```bash
# On the pod
which git npm python3
```

## What's Different from Local Setup

| Local | Runpod Pod |
|-------|-----------|
| UI + model on same machine | UI on local, model on pod |
| Model calls tools locally | Model calls tools on pod |
| Browser automation optional | **Full browser support included** |
| No GPU needed for UI | **GPU included for LLM** |
| Workspace: any local folder | **Workspace: /app/workspace** |

## Next Steps

1. Commit Dockerfile to repo
2. Build and test locally: `docker build -t qwen-coder-test . && docker run -p 8000:8000 qwen-coder-test`
3. Push to Runpod registry
4. Test pod deployment
5. Update runpod-monitor app to use this image

## Questions?

Check `/app/workspace` logs on the pod for errors:

```bash
# On pod, tail logs
docker logs <pod-container-id>

# Or if SSH'd in
tail -f ~/.config/qwen-coder-backend
```
