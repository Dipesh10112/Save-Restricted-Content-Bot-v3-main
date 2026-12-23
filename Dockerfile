FROM python:3.10-slim
ENV PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends git curl ffmpeg wget bash unzip && apt-get clean && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://deno.land/install.sh | sh
ENV PATH="/root/.deno/bin:$PATH"
WORKDIR /app
COPY requirements.txt .

RUN pip3 install --no-cache-dir wheel
RUN pip3 install --no-cache-dir -U -r requirements.txt
COPY . .
EXPOSE 5000

CMD ["sh", "-c", "python3 app.py & WEB_PID=$!; python3 main.py; STATUS=$?; kill $WEB_PID 2>/dev/null || true; exit $STATUS"]
