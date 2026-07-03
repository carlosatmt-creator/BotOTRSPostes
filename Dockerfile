FROM python:3.11-slim

# Evita travas em janelas de instalação interativa
ENV DEBIAN_FRONTEND=noninteractive

# Instala bibliotecas base de renderização do sistema necessárias para rodar o Chrome Headless
RUN apt-get update && apt-get install -y \
    wget \
    gnupg \
    curl \
    unzip \
    libglib2.0-0 \
    libnss3 \
    libgconf-2-4 \
    libfontconfig1 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxext6 \
    libxfixes3 \
    librandr2 \
    libgbm1 \
    libasound2 \
    && rm -rf /var/lib/apt/lists/*

# Adiciona repositório e instala o Google Chrome Estável Oficial do Linux
RUN wget -q -O - https://dl-ssl.google.com/linux/linux_signing_key.pub | apt-key add - \
    && echo "deb [arch=amd64] http://dl.google.com/linux/chrome/deb/ stable main" >> /etc/apt/sources.list \
    && apt-get update && apt-get install -y google-chrome-stable \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copia e instala pacotes Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia o código fonte e as configurações locais
COPY . .

# Expõe a porta que você solicitou como livre no ZimaOS
EXPOSE 4000

# Inicializa o servidor web nativo do Streamlit escutando na porta configurada
CMD ["streamlit", "run", "app.py", "--server.port=4000", "--server.address=0.0.0.0"]