"""Executor de agendamentos como processo próprio.

Roda só o laço que dispara os chamados agendados, sem servir tela nenhuma —
e é o ÚNICO processo que abre navegador. A API e o front apenas gravam
pedidos; quem executa é sempre este.

Motivo de existir: até a v1.20.0 o executor era uma thread dentro do processo
da interface, que só rodava quando alguém **abria a página**. Depois de um
restart do container ele ficava parado até o primeiro acesso — um `curl` na
porta devolvia 200 sem nada disparar. Como processo próprio, sobe junto com o
container e dispara mesmo que ninguém entre no sistema.

    python executor_main.py
"""
import logging
import signal
import sys
import threading

from core import ConfigManager, configurar_logging
from core.executor import EXECUTOR_INTERVALO_S, rodar_executor

logger = logging.getLogger(__name__)


def main():
    # console=True: sem isso `docker logs otrs_executor` mostraria só o pip.
    configurar_logging(console=True)
    logger.info("=" * 60)
    logger.info("Executor de agendamentos subindo como PROCESSO PRÓPRIO")
    logger.info(f"  intervalo do ciclo: {EXECUTOR_INTERVALO_S}s")
    logger.info("=" * 60)

    parar = threading.Event()

    def encerrar(signum, _frame):
        # Encerramento com ordem: o Docker manda SIGTERM no restart/stop e dá
        # um prazo antes do SIGKILL. Sem tratar, o processo morreria no meio de
        # uma execução e deixaria o agendamento presoem "executando" (o que a
        # recuperação na subida conserta, mas é melhor não precisar dela).
        logger.info(f"Sinal {signal.Signals(signum).name} recebido; encerrando após o ciclo atual.")
        parar.set()

    signal.signal(signal.SIGTERM, encerrar)
    signal.signal(signal.SIGINT, encerrar)

    try:
        rodar_executor(ConfigManager(), parar=parar)
    except Exception:
        logger.exception("Executor caiu com erro não tratado.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
