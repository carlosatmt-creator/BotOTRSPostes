import sys
import traceback
import logging
import time
import json
import os
import re
from datetime import datetime
from functools import wraps
import streamlit as st

# --- BLOCO DE IMPORTS SEGUROS ---
try:
    from dotenv import load_dotenv
    
    # Imports do Selenium
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.keys import Keys
    from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException
    from webdriver_manager.chrome import ChromeDriverManager
    
except ImportError as e:
    st.error(f"Erro de biblioteca faltando: {e}. Certifique-se de que o requirements.txt foi instalado.")
    sys.exit()

# ==============================================================================
# 0. CONFIGURAÇÕES, LOGGING E FUNÇÕES AUXILIARES
# ==============================================================================

LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

root_logger = logging.getLogger()
for handler in root_logger.handlers[:]:
    root_logger.removeHandler(handler)

log_file = os.path.join(LOG_DIR, f"bot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
file_handler = logging.FileHandler(log_file, encoding='utf-8')
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

logging.basicConfig(level=logging.INFO, handlers=[file_handler])
logger = logging.getLogger(__name__)

# --- DICIONÁRIOS DE CIDADES ---
CIDADES_ONNET = {
    "Patrocínio": "Noroeste de Minas", "Abadia dos Dourados": "Noroeste de Minas",
    "Araguari": "Noroeste de Minas", "Cruzeiro da Fortaleza": "Noroeste de Minas",
    "Guimarânia": "Noroeste de Minas", "Iraí de Minas": "Noroeste de Minas",
    "Monte Alegre de Minas": "Noroeste de Minas", "Prata": "Noroeste de Minas",
    "Tupaciguara": "Noroeste de Minas", "Uberlândia": "Noroeste de Minas",
    "Brejo Bonito": "Noroeste de Minas", "São João da Serra Negra": "Noroeste de Minas",
    "Buritizeiro": "Alto Paranaíba", "João Pinheiro": "Alto Paranaíba",
    "Patos de Minas": "Alto Paranaíba", "Pirapora": "Alto Paranaíba",
    "Presidente Olegário": "Alto Paranaíba", "São Gonçalo do Abaeté": "Alto Paranaíba",
    "Três Marias": "Alto Paranaíba", "Varjão de Minas": "Alto Paranaíba",
    "Várzea da Palma": "Alto Paranaíba", "Lagoa Formosa": "Alto Paranaíba"
}

CIDADES_SEMPRE = {
    "Abaeté": "Central Mineira", "Aguanil": "Centro Oeste", "Araçaí": "Metrop. Sub 3",
    "Araújos": "Oeste de Minas", "Arcos": "Centro Oeste", "Baldim": "Metrop. Sub 3",
    "Bambuí": "Oeste de Minas", "Barbacena": "Sul de Minas", "Barueri": "São Paulo",
    "Belo Horizonte": "Metrop. Sub 1", "Belo Vale": "Metrop. Sub 2", "Betim": "Metrop. Sub 1",
    "Biquinhas": "Central Mineira", "Boa Esperança": "Centro Oeste", "Bom Despacho": "Central Mineira",
    "Bom Sucesso": "Sul de Minas", "Bonfim": "Metrop. Sub 2", "Brumadinho": "Metrop. Sub 2",
    "Cachoeira da Prata": "Metrop. Sub 3", "Caetanópolis": "Metrop. Sub 3", "Camacho": "Oeste de Minas",
    "Campo Belo": "Centro Oeste", "Cana Verde": "Centro Oeste", "Candeias": "Centro Oeste",
    "Capim Branco": "Metrop. Sub 3", "Carmo da Cachoeira": "Sul de Minas", "Carmo da Mata": "Centro Oeste",
    "Carmo do Cajuru": "Metrop. Sub 1", "Carmópolis de Minas": "Centro Oeste", "Carrancas": "Sul de Minas",
    "Cedro do Abaeté": "Central Mineira", "Cláudio": "Oeste de Minas", "Conceição do Pará": "Central Mineira",
    "Conselheiro Lafaiete": "Metrop. Sub 1", "Contagem": "Metrop. Sub 1", "Coqueiral": "Sul de Minas",
    "Cordisburgo": "Metrop. Sub 3", "Cotia": "São Paulo", "Cristais": "Centro Oeste",
    "Crucilândia": "Metrop. Sub 2", "Córrego Danta": "Central Mineira", "Córrego Fundo": "Centro Oeste",
    "Divinópolis": "Oeste de Minas", "Dores do Indaiá": "Central Mineira", "Doresópolis": "Oeste de Minas",
    "Esmeraldas": "Metrop. Sub 1", "Estrela do Indaiá": "Central Mineira", "Extrema": "Sul de Minas",
    "Florestal": "Metrop. Sub 1", "Formiga": "Centro Oeste", "Fortuna de Minas": "Metrop. Sub 3",
    "Funilândia": "Metrop. Sub 3", "Ibirité": "Metrop. Sub 2", "Ibituruna": "Sul de Minas",
    "Igarapé": "Metrop. Sub 1", "Igaratinga": "Central Mineira", "Iguatama": "Oeste de Minas",
    "Ijaci": "Sul de Minas", "Ingaí": "Sul de Minas", "Inhaúma": "Metrop. Sub 3",
    "Itaguara": "Metrop. Sub 1", "Itapecerica": "Oeste de Minas", "Itatiaiuçu": "Metrop. Sub 1",
    "Itaúna": "Metrop. Sub 1", "Itumirim": "Sul de Minas", "Itutinga": "Sul de Minas",
    "Jaboticatubas": "Metrop. Sub 3", "Japaraíba": "Oeste de Minas", "Jequitibá": "Metrop. Sub 3",
    "Juatuba": "Metrop. Sub 1", "Juiz de Fora": "Sul de Minas", "Lagoa Santa": "Metrop. Sub 3",
    "Lagoa da Prata": "Oeste de Minas", "Lavras": "Sul de Minas", "Leandro Ferreira": "Central Mineira",
    "Luminárias": "Sul de Minas", "Luz": "Central Mineira", "Maravilhas": "São Paulo",
    "Martinho Campos": "Central Mineira", "Mateus Leme": "Metrop. Sub 1", "Matozinhos": "Metrop. Sub 3",
    "Matutina": "Central Mineira", "Moeda": "Metrop. Sub 2", "Moema": "Oeste de Minas",
    "Morada Nova de Minas": "Central Mineira", "Mário Campos": "Metrop. Sub 2", "Nazareno": "Sul de Minas",
    "Nepomuceno": "Sul de Minas", "Nova Lima": "Metrop. Sub 2", "Nova Serrana": "Central Mineira",
    "Oliveira": "Centro Oeste", "Onça de Pitangui": "Central Mineira", "Paineiras": "Central Mineira",
    "Pains": "Centro Oeste", "Paraopeba": "Metrop. Sub 3", "Pará de Minas": "Central Mineira",
    "Passa Tempo": "Centro Oeste", "Pedra do Indaiá": "Oeste de Minas", "Perdigão": "Oeste de Minas",
    "Perdões": "Sul de Minas", "Piedade dos Gerais": "Metrop. Sub 2", "Pimenta": "Oeste de Minas",
    "Piracema": "Metrop. Sub 1", "Pitangui": "Central Mineira", "Piumhi": "Oeste de Minas",
    "Pompéu": "Central Mineira", "Pouso Alegre": "Sul de Minas", "Prudente de Morais": "Metrop. Sub 3",
    "Quartel Geral": "Central Mineira", "Ribeirão Vermelho": "Sul de Minas", "Rio Manso": "Metrop. Sub 2",
    "Sabará": "Metrop. Sub 1", "Santana de Pirapama": "Metrop. Sub 3", "Santana do Jacaré": "Centro Oeste",
    "Santo Antônio do Amparo": "Sul de Minas", "Santo Antônio do Monte": "Oeste de Minas",
    "Sarzedo": "Metrop. Sub 2", "Serra da Saudade": "Central Mineira", "Sete Lagoas": "Metrop. Sub 3",
    "São Bento Abade": "Sul de Minas", "São Francisco de Paula": "Centro Oeste", "São Gonçalo do Pará": "Central Mineira",
    "São Gotardo": "Central Mineira", "São Joaquim de Bicas": "Metrop. Sub 1", "São José da Varginha": "Central Mineira",
    "São João del Rei": "Sul de Minas", "São Paulo": "São Paulo", "São Roque de Minas": "Centro Oeste",
    "São Sebastião do Oeste": "Centro Oeste", "São Thomé das Letras": "Sul de Minas", "São Tiago": "Sul de Minas",
    "Tiros": "Central Mineira", "Três Corações": "Sul de Minas", "Vargem Bonita": "Centro Oeste"
}

CIDADES_POR_EMPRESA = {
    "OnNet": CIDADES_ONNET,
    "Sempre": CIDADES_SEMPRE,
}

def obter_cidades_empresa(empresa):
    return sorted(CIDADES_POR_EMPRESA.get(empresa, CIDADES_ONNET).keys())

def obter_regiao_cidade(empresa, city):
    return CIDADES_POR_EMPRESA.get(empresa, CIDADES_ONNET).get(city, "")

def retry(max_attempts=None, delay=None):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            instancia_robo = args[0] if args else None
            attempts = max_attempts
            wait_time = delay
            
            if attempts is None:
                attempts = int(instancia_robo.config.get("NUMERO_TENTATIVAS", "3")) if instancia_robo and hasattr(instancia_robo, 'config') else 3
            if wait_time is None:
                wait_time = int(instancia_robo.config.get("DELAY_ENTRE_TENTATIVAS", "2")) if instancia_robo and hasattr(instancia_robo, 'config') else 2

            for tentativa in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except (TimeoutException, StaleElementReferenceException, NoSuchElementException) as e:
                    if tentativa == attempts:
                        logger.error(f"❌ {func.__name__} falhou após {attempts} tentativas: {e}")
                        raise
                    logger.warning(f"⚠️ {func.__name__} falhou (tentativa {tentativa}/{attempts}). Aguardando {wait_time}s...")
                    time.sleep(wait_time)
        return wrapper
    return decorator

def validar_dados(dados):
    erros = []
    if not dados.get('assunto') or len(dados['assunto'].strip()) == 0:
        erros.append("Assunto é obrigatório")
    if not dados.get('localizacao') or len(dados['localizacao'].strip()) == 0:
        erros.append("Localização é obrigatória")
    
    empresa = dados.get('empresa', 'OnNet')
    city = dados.get('cidade', '').strip()
    if not city:
        erros.append("Cidade deve ser selecionada")
    else:
        cidades_validas = CIDADES_POR_EMPRESA.get(empresa, CIDADES_ONNET)
        if city not in cidades_validas:
            erros.append(f"A cidade '{city}' não é válida para a empresa '{empresa}'.")
            
    if len(dados['assunto']) < 5:
        erros.append("Assunto deve ter no mínimo 5 caracteres")
    if len(dados['assunto']) > 200:
        erros.append("Assunto não pode exceder 200 caracteres")
    return erros

# ==============================================================================
# 1. GERENCIADOR DE CONFIGURAÇÃO (.env)
# ==============================================================================
class ConfigManager:
    def __init__(self, filepath=".env"):
        diretorio_do_script = os.path.dirname(os.path.abspath(__file__))
        self.filepath = os.path.join(diretorio_do_script, filepath)
        
        self.config = {
            "USUARIO": "", "SENHA": "", "TIMEOUT_PADRAO": "20",
            "TIMEOUT_LOGIN": "15", "TIMEOUT_NAVEGACAO": "10",
            "MODO_HEADLESS": "True", "MODO_DEBUG": "True",
            "NUMERO_TENTATIVAS": "3", "DELAY_ENTRE_TENTATIVAS": "2",
            "URL_SISTEMA": "https://atende.sempre.net.br/"
        }
        self.load()

    def load(self):
        if os.path.exists(self.filepath):
            load_dotenv(self.filepath, override=True)
        for key in self.config:
            val = os.getenv(key)
            if val is not None:
                self.config[key] = val

    def get(self, key, default=None):
        return self.config.get(key, default)

    def set(self, key, value):
        self.config[key] = str(value)

    def save(self):
        lines = []
        written_keys = set()
        if os.path.exists(self.filepath):
            with open(self.filepath, "r", encoding="utf-8") as f:
                lines = f.readlines()
        
        new_lines = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                parts = stripped.split("=", 1)
                key = parts[0].strip()
                if key in self.config:
                    new_lines.append(f"{key}={self.config[key]}\n")
                    written_keys.add(key)
                    continue
            new_lines.append(line)

        for key, val in self.config.items():
            if key not in written_keys:
                if new_lines and not new_lines[-1].endswith("\n"):
                    new_lines.append("\n")
                new_lines.append(f"{key}={val}\n")
        
        with open(self.filepath, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
        os.environ.update(self.config)

# ==============================================================================
# 2. O ROBÔ (BACKEND - Selenium Headless Otimizado para Docker)
# ==============================================================================
class OTRSRobot:
    def __init__(self, config_manager, status_callback=None):
        self.config = config_manager
        self.status_callback = status_callback
        self.driver = None

    def log_status(self, msg):
        if self.status_callback:
            self.status_callback(msg)
        logger.info(msg)

    def esperar_ajax(self, timeout=15):
        try:
            wait_ajax = WebDriverWait(self.driver, timeout)
            wait_ajax.until(lambda d: d.execute_script("return typeof jQuery === 'undefined' || jQuery.active === 0"))
            time.sleep(0.5)
        except Exception:
            logger.warning("⚠️ Tempo limite do AJAX atingido.")

    @retry()
    def selecionar_item(self, nome_campo, seletor_css, texto_busca, num_setas, scroll=False, wait_obj=None):
        self.log_status(f"📌 Preenchendo {nome_campo}...")
        try:
            campo = wait_obj.until(EC.element_to_be_clickable((By.CSS_SELECTOR, seletor_css)))
            if scroll:
                self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", campo)
                time.sleep(0.5)
            
            campo.click()
            time.sleep(0.3)
            campo.click()
            campo.send_keys(Keys.CONTROL + "a")
            campo.send_keys(Keys.BACKSPACE)
            time.sleep(0.2)
            
            campo.send_keys(texto_busca)
            time.sleep(1.5)
            
            for _ in range(num_setas):
                self.driver.switch_to.active_element.send_keys(Keys.ARROW_DOWN)
                time.sleep(0.15)
            
            self.driver.switch_to.active_element.send_keys(Keys.ENTER)
            self.log_status(f"✅ OK ({nome_campo})")
        except Exception as e:
            logger.error(f"❌ ERRO em {nome_campo}: {str(e)}")
            raise

    def executar(self, dados):
        self.driver = None
        timeout_padrao = int(self.config.get("TIMEOUT_PADRAO", "20"))
        url_sistema = self.config.get("URL_SISTEMA", "https://atende.sempre.net.br/")
        usuario = self.config.get("USUARIO", "")
        senha = self.config.get("SENHA", "")

        try:
            erros = validar_dados(dados)
            if erros:
                self.log_status(f"❌ Validação falhou: {', '.join(erros)}")
                return False
            
            self.log_status(f"📱 Abrindo Chrome em modo isolado (Docker Headless) para [{dados['empresa']}]...")
            
            service = Service(ChromeDriverManager().install())
            options = webdriver.ChromeOptions()
            
            # Configurações brutas obrigatórias para não quebrar no Docker/Headless
            options.add_argument("--headless=new")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-gpu")
            options.add_argument("--window-size=1920,1080")
            
            self.driver = webdriver.Chrome(service=service, options=options)
            wait = WebDriverWait(self.driver, timeout_padrao)
            
            # --- A. LOGIN ---
            self.log_status(f"🔐 Acessando {url_sistema}...")
            self.driver.get(url_sistema)
            
            try:
                wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#User"))).send_keys(usuario)
                self.driver.find_element(By.CSS_SELECTOR, "#Password").send_keys(senha)
                self.driver.find_element(By.CSS_SELECTOR, "#LoginButton").click()
                wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#nav-Tickets")))
                self.log_status("✅ Login efetuado com sucesso!")
            except TimeoutException:
                self.log_status("❌ Falha no Login. Verifique as credenciais.")
                return False
            
            # --- B. NAVEGAÇÃO ---
            self.log_status("📋 Navegando para Novo Ticket...")
            wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#nav-Tickets > a > span"))).click()
            wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#nav-Tickets-Newemailticket > a"))).click()
            
            # --- C. PREENCHIMENTO DOS CAMPOS ---
            self.log_status("📋 Preenchendo campos dinâmicos do formulário...")
            self.selecionar_item("CLIENTE", "#ToCustomer", "carlos", 6, wait_obj=wait)
            self.esperar_ajax()
            
            setas_fila = 3 if dados["empresa"] == "Sempre" else 5
            self.selecionar_item("FILA", "#Dest_Search", "cemig", setas_fila, wait_obj=wait)
            self.esperar_ajax()
            
            self.selecionar_item("SERVIÇO", "#ServiceID_Search", "troca", 4, wait_obj=wait)
            self.esperar_ajax()
            
            self.selecionar_item("TIPO", "#TypeID_Search", "inter", 1, wait_obj=wait)
            self.esperar_ajax()
            
            self.selecionar_item("SLA", "#SLAID_Search", "5", 1, wait_obj=wait)
            self.esperar_ajax()
            
            self.selecionar_item("CONTRATO", "#DynamicField_CustomerContract_Search", "dso", 1, scroll=True, wait_obj=wait)
            self.esperar_ajax()
            
            # --- D. ASSUNTO E TEXTO ---
            self.log_status("📝 Preenchendo assunto e corpo...")
            campo_assunto = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#Subject")))
            campo_assunto.clear()
            campo_assunto.send_keys(dados['assunto'])
            
            div_bar = "=" * 50
            texto_final = (f"{div_bar}\n"
                           f"Cidade: {dados['cidade']}\n"
                           f"Regional: {dados['regiao']}\n"
                           f"Localização: {dados['localizacao']}\n"
                           f"Data da troca de Postes: {dados['data']}\n"
                           f"Quantidade de Postes: {dados['qtd_postes']}\n"
                           f"Horário: {dados['horario']}\n"
                           f"{div_bar}\n\n"
                           f"{dados['texto']}\n\n"
                           f"{div_bar}")
            
            try:
                iframe = self.driver.find_element(By.CSS_SELECTOR, "iframe.cke_wysiwyg_frame")
                self.driver.switch_to.frame(iframe)
                corpo = self.driver.find_element(By.CSS_SELECTOR, "body")
                corpo.click()
                self.driver.execute_script("arguments[0].innerText = arguments[1];", corpo, texto_final)
                
                if dados['arquivos']:
                    self.log_status("🖼️ Embutindo imagens base64 no documento...")
                    import base64
                    import mimetypes
                    
                    html_imagens = "<br/><br/><div style='display: block; width: 100%;'>"
                    for idx, arq in enumerate(dados['arquivos']):
                        if os.path.exists(arq):
                            mime_type, _ = mimetypes.guess_type(arq) or ("image/png", None)
                            with open(arq, "rb") as img_file:
                                b64_data = base64.b64encode(img_file.read()).decode('utf-8')
                            html_imagens += (
                                f'<img src="data:{mime_type};base64,{b64_data}" width="200" '
                                f'style="margin-right: 15px; margin-bottom: 15px; display: inline-block; vertical-align: top;"/>'
                            )
                            if (idx + 1) % 3 == 0:
                                html_imagens += "<br/>"
                    html_imagens += "</div><br/>"
                    self.driver.execute_script(
                        "var div = document.createElement('div'); div.innerHTML = arguments[0]; "
                        "while (div.firstChild) { document.body.appendChild(div.firstChild); }", html_imagens
                    )
                self.driver.switch_to.default_content()
            except Exception:
                self.driver.switch_to.default_content()
                campo_simples = self.driver.find_element(By.CSS_SELECTOR, "#RichText")
                campo_simples.clear()
                self.driver.execute_script("arguments[0].value = arguments[1];", campo_simples, texto_final)
            
            # --- E. UPLOAD DE ARQUIVOS ---
            if dados['arquivos']:
                self.log_status(f"📎 Anexando {len(dados['arquivos'])} arquivo(s)...")
                try:
                    input_file = self.driver.find_element(By.CSS_SELECTOR, "input[type='file']")
                    for arq in dados['arquivos']:
                        if os.path.exists(arq):
                            input_file.send_keys(arq)
                            time.sleep(0.8)
                except Exception as e:
                    logger.warning(f"⚠️ Erro no upload: {e}")

            # --- F. ENVIO E CAPTURA ---
            self.log_status("🚀 Enviando o chamado principal...")
            wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#submitRichText"))).click()
            
            link_notificacao = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".MessageBox.Notice p a")))
            num_chamado = "".join(re.findall(r"\d+", link_notificacao.text))
            self.log_status(f"🎉 Chamado {num_chamado} criado com sucesso!")
            
            link_notificacao.click()
            self.esperar_ajax()

            # --- G. OPÇÃO DIVIDIR ---
            self.log_status("✂️ Localizando a opção 'Dividir'...")
            try:
                wait.until(EC.element_to_be_clickable((By.LINK_TEXT, "Dividir"))).click()
            except Exception:
                wait.until(EC.element_to_be_clickable((By.PARTIAL_LINK_TEXT, "Dividir"))).click()
            self.esperar_ajax()

            # --- H. CONFIRMAR DIVISÃO NO MODAL ---
            self.log_status("💥 Confirmando a divisão do chamado no modal...")
            time.sleep(2)
            self.driver.execute_script("$('#SplitSubmit').click();")
            time.sleep(3)
            self.esperar_ajax()

            # --- I. FILA DO CHAMADO FILHO ---
            self.log_status("📋 Selecionando a Fila do Chamado Filho...")
            mapa_setas_regionais = {
                "Alto Paranaíba": 1, "Central Mineira": 3, "Centro Oeste": 4, "Grande BH": 6,
                "Metropolitana 2 - Intersete": 7, "Metrop. Sub 1": 8, "Metrop. Sub 2": 9,
                "Metrop. Sub 3": 10, "Noroeste de Minas": 12, "Oeste de Minas": 13, "Sul de Minas": 14
            }
            regional_atual = dados.get('regiao', '')
            setas_adicionais = mapa_setas_regionais.get(regional_atual, 12)

            campo_fila_filho = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#Dest_Search")))
            campo_fila_filho.click()
            campo_fila_filho.send_keys(Keys.CONTROL + "a")
            campo_fila_filho.send_keys(Keys.BACKSPACE)
            campo_fila_filho.send_keys("ROT")
            time.sleep(2.0)
            
            for _ in range(7):
                self.driver.switch_to.active_element.send_keys(Keys.ARROW_DOWN)
                time.sleep(0.1)
            self.driver.switch_to.active_element.send_keys(Keys.ARROW_RIGHT)
            time.sleep(2.0)
            
            for _ in range(setas_adicionais):
                self.driver.switch_to.active_element.send_keys(Keys.ARROW_DOWN)
                time.sleep(0.1)
            self.driver.switch_to.active_element.send_keys(Keys.ENTER)
            self.esperar_ajax()

            # --- J. CAMPOS CHAMADO FILHO ---
            self.log_status("📋 Preenchendo campos do Chamado Filho...")
            self.selecionar_item("SERVIÇO", "#ServiceID_Search", "poste", 4, wait_obj=wait)
            self.esperar_ajax()
            
            wait.until(EC.alert_is_present())
            self.driver.switch_to.alert.dismiss()
            self.esperar_ajax()
            
            self.selecionar_item("SLA", "#SLAID_Search", "5", 1, wait_obj=wait)
            self.esperar_ajax()

            # --- K. FINALIZAR E ENVIAR ---
            self.log_status("⏳ Aguardando 5 segundos regulamentares...")
            time.sleep(5.0)
            btn_enviar_filho = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#submitRichText")))
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn_enviar_filho)
            time.sleep(0.5)
            btn_enviar_filho.click()
            self.esperar_ajax()
            self.log_status("🎉 [SUCESSO] Processo concluído de ponta a ponta com sucesso!")
            return True
            
        except Exception as e:
            logger.error(f"❌ Erro crítico: {str(e)}", exc_info=True)
            self.log_status(f"❌ Erro crítico na execução: {str(e)}")
            return False
        finally:
            if self.driver:
                try: self.driver.quit()
                except Exception: pass

# ==============================================================================
# 3. INTERFACE WEB INTERATIVA (STREAMLIT NATIVO)
# ==============================================================================
st.set_page_config(page_title="Automação OTRS - Postes", page_icon="🔧", layout="centered")

# Inicia o gerenciador de configurações
if "config_mgr" not in st.session_state:
    st.session_state.config_mgr = ConfigManager()

config_mgr = st.session_state.config_mgr

st.title("🔧 SOLICITAÇÃO DE POSTES")
st.caption("Automação Homologada OTRS — Versão Web Headless (ZimaOS)")

tab_solicitacao, tab_config = st.tabs(["📝 Formulário de Solicitação", "⚙️ Parâmetros do .env"])

with tab_solicitacao:
    # Card Empresa
    st.markdown("### 🏢 Empresa alvo")
    empresa_sel = st.selectbox("Selecione a Empresa:", ["OnNet", "Sempre"])
    
    st.markdown("---")
    st.markdown("### 📅 Data e Localização")
    
    col1, col2 = st.columns(2)
    with col1:
        data_input = st.date_input("Data da troca de Postes:", datetime.now())
        data_sel = data_input.strftime("%d/%m/%Y")
    with col2:
        horario_sel = st.text_input("Horário:", datetime.now().strftime("%H:%M"))
        
    col3, col4 = st.columns([1, 2])
    with col3:
        qtd_nao_informada = st.checkbox("Qtd. Não Informada", value=False)
    with col4:
        if qtd_nao_informada:
            st.text_input("Quantidade de Postes:", value="Não informada", disabled=True)
            qtd_postes_sel = "Não informada"
        else:
            qtd_postes_sel = st.text_input("Quantidade de Postes:", value="1")

    # Autocomplete Nativo Inteligente com Selectbox pesquisável
    lista_cidades = obter_cidades_empresa(empresa_sel)
    cidade_sel = st.selectbox("Selecione a Cidade:", lista_cidades)
    
    # Busca a região em tempo real baseado no dicionário original
    regiao_sel = obter_regiao_cidade(empresa_sel, cidade_sel)
    st.text_input("Região identificada pelo sistema:", value=regiao_sel, disabled=True)
    
    st.markdown("---")
    st.markdown("### 📱 Detalhes do Chamado")
    
    origem_sel = st.radio("Origem da Solicitação:", ["💬 Grupo WhatsApp", "📧 E-mail"], horizontal=True)
    
    # Atualiza o padrão do assunto dinamicamente igual ao comportamento antigo
    assunto_padrao = f"Troca de postes {data_sel} - {cidade_sel}" if "WhatsApp" in origem_sel else ""
    assunto_sel = st.text_input("Assunto do Ticket:", value=assunto_padrao)
    
    texto_sel = st.text_area("Detalhes adicionais da solicitação:", placeholder="Digite aqui os detalhes adicionais...")
    local_sel = st.text_input("Link ou Geolocalização da Obra:")
    
    # Tratamento de Anexos Nativo do Streamlit
    arquivos_carregados = st.file_uploader("📎 Adicione imagens para embutir e anexar (PNG/JPG):", accept_multiple_files=True, type=["png", "jpg", "jpeg"])
    
    caminhos_temporarios = []
    if arquivos_carregados:
        temp_dir = os.path.join(os.path.dirname(__file__), "temp_uploads")
        os.makedirs(temp_dir, exist_ok=True)
        for arq in arquivos_carregados:
            p_completo = os.path.join(temp_dir, arq.name)
            with open(p_completo, "wb") as f:
                f.write(arq.getbuffer())
            caminhos_temporarios.append(p_completo)

    st.markdown("<br/>", unsafe_allow_html=True)
    
    # Caixa dinâmica de log em tempo real
    status_container = st.empty()
    
    if st.button("▶ INICIAR AUTOMAÇÃO AUTOMÁTICA", type="primary", use_container_width=True):
        dados_input = {
            "empresa": empresa_sel, "assunto": assunto_sel, "texto": texto_sel,
            "localizacao": local_sel, "cidade": cidade_sel, "regiao": regiao_sel,
            "data": data_sel, "qtd_postes": qtd_postes_sel, "horario": horario_sel,
            "arquivos": caminhos_temporarios
        }
        
        erros_validacao = validar_dados(dados_input)
        if erros_validacao:
            st.error(f"Por favor, corrija os erros de validação antes de prosseguir:\n\n" + "\n".join([f"- {e}" for e in erros_validacao]))
        else:
            with st.spinner("Executando robô OTRS... Acompanhe o log abaixo:"):
                # Passa a caixinha de log diretamente como callback
                def render_status(mensagem):
                    status_container.code(f"🤖 [STATUS BOT]: {mensagem}")
                
                robot = OTRSRobot(config_mgr, status_callback=render_status)
                resultado = robot.executar(dados_input)
                
                if resultado:
                    st.success("🎉 Processo concluído com êxito! Os chamados foram abertos e divididos corretamentes no OTRS.")
                else:
                    st.error("❌ A automação falhou. Verifique os logs gerados na tela para identificar o ponto crítico.")
                    
            # Limpa arquivos temporários após o processamento
            for cp in caminhos_temporarios:
                if os.path.exists(cp):
                    os.remove(cp)

with tab_config:
    st.markdown("### 🔒 Acesso Restrito")
    
    # --- DEFINA SUA SENHA DE ACESSO AQUI ---
    # Altere "admin123" para a senha que você quiser usar para liberar essa aba
    SENHA_MASTER_CORRETA = "admin123" 
    
    # Campo para digitar a senha master
    senha_master_digitada = st.text_input(
        "Digite a senha de administrador para acessar os parâmetros do .env:", 
        type="password", 
        key="senha_master_painel"
    )

    # Só mostra as configurações se a senha estiver correta
    if senha_master_digitada == SENHA_MASTER_CORRETA:
        st.success("🔓 Acesso liberado!")
        st.markdown("---")
        
        st.markdown("### 🔐 Credenciais do OTRS")
        u_env = st.text_input("Usuário:", value=config_mgr.get("USUARIO", ""))
        s_env = st.text_input("Senha:", value=config_mgr.get("SENHA", ""), type="password")
        url_env = st.text_input("URL do OTRS:", value=config_mgr.get("URL_SISTEMA", ""))
        
        st.markdown("### ⏳ Controle de Fluxo e Timeouts")
        col_t1, col_t2, col_t3 = st.columns(3)
        with col_t1:
            t_padrao = st.text_input("Timeout Padrão:", value=config_mgr.get("TIMEOUT_PADRAO", "20"))
        with col_t2:
            t_login = st.text_input("Timeout Login:", value=config_mgr.get("TIMEOUT_LOGIN", "15"))
        with col_t3:
            t_nav = st.text_input("Timeout Navegação:", value=config_mgr.get("TIMEOUT_NAVEGACAO", "10"))
            
        col_r1, col_r2 = st.columns(2)
        with col_r1:
            n_tentativas = st.text_input("Nº Max de Retentativas:", value=config_mgr.get("NUMERO_TENTATIVAS", "3"))
        with col_r2:
            d_tentativas = st.text_input("Delay entre Retries (s):", value=config_mgr.get("DELAY_ENTRE_TENTATIVAS", "2"))
            
        if st.button("💾 Gravar alterações no .env", type="secondary"):
            config_mgr.set("USUARIO", u_env)
            config_mgr.set("SENHA", s_env)
            config_mgr.set("URL_SISTEMA", url_env)
            config_mgr.set("TIMEOUT_PADRAO", t_padrao)
            config_mgr.set("TIMEOUT_LOGIN", t_login)
            config_mgr.set("TIMEOUT_NAVEGACAO", t_nav)
            config_mgr.set("NUMERO_TENTATIVAS", n_tentativas)
            config_mgr.set("DELAY_ENTRE_TENTATIVAS", d_tentativas)
            config_mgr.save()
            st.success("Configurações atualizadas no arquivo físico `.env` com sucesso!")
            
    elif senha_master_digitada != "":
        # Se digitou algo e não confere com a senha master
        st.error("❌ Senha incorreta! Acesso negado às configurações do sistema.")