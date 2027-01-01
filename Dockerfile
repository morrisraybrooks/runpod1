# Runpod Qwen Coder - Complete LLM coding tool with full tool support
# This image provides all tools the model needs: file ops, shell, browser automation,
# web search, and more. The model can use all of them as tool calls.

FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04

# Prevent interactive prompts
ENV DEBIAN_FRONTEND=noninteractive

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.11 \
    python3.11-venv \
    python3.11-dev \
    python3-pip \
    nodejs \
    npm \
    git \
    curl \
    wget \
    build-essential \
    ca-certificates \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# Install Chromium and dependencies for browser automation
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium-browser \
    chromium-chromedriver \
    libnss3 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libgbm1 \
    libxkbcommon0 \
    libxss1 \
    libxcomposite1 \
    libxdamage1 \
    libxext6 \
    libxfixes3 \
    libxrandr2 \
    libxtst6 \
    fonts-liberation \
    libappindicator3-1 \
    libu2f-udev \
    xdg-utils \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# Create app directory
WORKDIR /app

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy package.json and install Node dependencies (Playwright for browser automation)
COPY package.json package-lock.json ./
RUN npm ci && npm cache clean --force

# Install Playwright browsers (Chromium)
RUN npx playwright install chromium

# Copy application code
COPY server.py harness.py look.py cli.py ./
COPY index.html ./

# Create workspace directory
RUN mkdir -p /app/workspace

# Expose port for Qwen Coder
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

# Environment variables for runpod
ENV QWEN_PORT=8000
ENV QWEN_WORKSPACE=/app/workspace
ENV QWEN_MAX_STEPS=40
ENV QWEN_CTX_CHARS=400000
ENV QWEN_VERIFY=on
ENV QWEN_CONFINE=on
ENV RUNPOD_POD_ID=1

# Start the server
CMD ["python3", "server.py"]
