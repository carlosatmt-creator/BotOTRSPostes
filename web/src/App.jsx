import { useCallback, useEffect, useState } from 'react'
import { api, registrarPerdaDeSessao } from './api.js'
import { auth } from './sessao.js'
import { VERSAO_BUNDLE, bundleDesatualizado } from './versao.js'
import { chamadosSemAviso, discoSaudavel, executorSaudavel } from './saude-dados.js'
import { TIPOS_DA_ABA_NOTIFICACOES } from './tipos-servico.js'
import { abaEfetiva, abasVisiveis } from './papeis.js'
import { Aviso, Botao, Vazio } from './ui.jsx'
import {
  Activity, AlertTriangle, Bell, Calendar, ClipboardCheck, Cpu, FileText, HardDrive, History,
  ScrollText, Settings, ShieldCheck, User, Wrench,
} from 'lucide-react'

// As abas em dados, não em JSX repetido: a marcação de cada uma é idêntica e
// só o rótulo e o ícone mudam. Acrescentar uma aba passa a ser uma linha.
const ABAS = [
  { id: 'formulario',   rotulo: 'Troca de Postes',        icone: FileText },
  { id: 'notificacoes', rotulo: 'Notificações e Mutirões', icone: Bell },
  { id: 'agendados',    rotulo: 'Agendados',              icone: Calendar },
  { id: 'historico',    rotulo: 'Histórico',              icone: History },
  { id: 'fechamento',   rotulo: 'Fechamento',             icone: ClipboardCheck },
  { id: 'config',       rotulo: 'Configurações',          icone: Settings },
  { id: 'changelog',    rotulo: 'Changelog',              icone: ScrollText },
]

/**
 * Um sinal do cabeçalho. A cor carrega a informação — verde/vermelho diz o
 * estado antes de qualquer leitura — e o `title` traz o detalhe (quantos GB
 * livres, quando foi o último sinal) para quem quiser parar o mouse.
 */
function SinalDeSaude({ ok, icone: Icone, titulo, children }) {
  return (
    <span title={titulo}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full font-medium ${ok
            ? 'bg-emerald-500/10 text-emerald-300'
            : 'bg-rose-500/15 text-rose-300'}`}>
      {/* Sem pulsar: um ponto verde que pisca para sempre puxa o olho para o
          único lugar da tela onde não há nada a fazer. O vermelho é que
          precisa chamar atenção, e ele vem com ícone. */}
      {ok
        ? <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
        : <Icone className="w-3.5 h-3.5" aria-hidden="true" />}
      {children}
    </span>
  )
}
import Login from './componentes/Login.jsx'
import AvisoPausa from './componentes/AvisoPausa.jsx'
import Formulario from './componentes/Formulario.jsx'
import Agendados from './componentes/Agendados.jsx'
import Historico from './componentes/Historico.jsx'
import Fechamento from './componentes/Fechamento.jsx'
import Configuracoes from './componentes/Configuracoes.jsx'
import Changelog from './componentes/Changelog.jsx'

export default function App() {
  const [aba, definirAba] = useState('formulario')
  const [saude, definirSaude] = useState(null)
  // Guarda o NÚMERO do chamado em andamento, não um booleano: com mais de um
  // chamado sem aviso, um booleano desabilitaria todos os botões de uma vez.
  const [reconhecendo, definirReconhecendo] = useState(null)
  const [erroReconhecer, definirErroReconhecer] = useState(null)
  const [qtdAgendados, definirQtdAgendados] = useState(null)
  // Pedidos de alteração esperando um admin (v1.65.0). Só o admin os conta:
  // para o usuário comum a contagem não leva a nenhuma ação dele.
  const [qtdPedidos, definirQtdPedidos] = useState(0)
  // `undefined` = ainda perguntando ao servidor; `null` = não autenticado.
  // A distinção importa: sem ela a tela pisca o login por um instante a cada
  // carga de página de quem JÁ está logado pelo "lembrar-me".
  const [sessao, definirSessao] = useState(undefined)
  const [saidaIncompleta, definirSaidaIncompleta] = useState(false)

  const perguntarQuemSou = useCallback(() => {
    auth.eu()
      .then((r) => definirSessao(r.autenticado ? r : { ...r, autenticado: false }))
      .catch(() => definirSessao({ autenticado: false, ha_usuarios: true }))
  }, [])

  useEffect(() => { perguntarQuemSou() }, [perguntarQuemSou])

  // Qualquer 401 vindo da API significa sessão caída (expirou, logout em outra
  // aba, usuário excluído). Voltar para o login é a única ação útil.
  useEffect(() => {
    registrarPerdaDeSessao(() => definirSessao({ autenticado: false, ha_usuarios: true }))
  }, [])

  // Quem encerra a sessão é o SERVIDOR — apagar o cookie sozinho deixaria o
  // token valendo. Se a chamada falhar, a tela não pode simplesmente mostrar o
  // login: em máquina compartilhada, quem chegasse depois apertaria F5 e
  // entraria com a sessão de quem "saiu". Voltar ao login continua certo (é o
  // que a pessoa pediu), mas ela precisa saber que o encerramento não valeu.
  async function sair() {
    definirSaidaIncompleta(false)
    try {
      await auth.sair()
    } catch {
      definirSaidaIncompleta(true)
    } finally {
      definirSessao({ autenticado: false, ha_usuarios: true })
      definirAba('formulario')
    }
  }

  const papel = sessao?.papel
  const atualizarCabecalho = useCallback(() => {
    // `/saude` responde 503 quando algo está errado, e o fetch NÃO rejeita
    // nesse caso — por isso lemos o corpo mesmo assim; ele traz `problemas`.
    api.saude()
      .then((s) => { definirSaude(s); definirQtdAgendados(s.agendamentos_abertos) })
      .catch(() => definirSaude({ ok: false, problemas: ['API fora do ar'] }))
    if (papel === 'admin') {
      api.pedidosDeAlteracao()
        .then((p) => definirQtdPedidos(p.pendentes.length))
        .catch(() => {})
    }
  }, [papel])

  const autenticado = sessao?.autenticado === true
  useEffect(() => {
    if (!autenticado) return
    atualizarCabecalho()
    const t = setInterval(atualizarCabecalho, 30000)
    return () => clearInterval(t)
  }, [atualizarCabecalho, autenticado])

  // Sem sessão, a tela de login também precisa saber se a automação está
  // pausada (v1.66.0): o `/saude` é rota livre, e o aviso é para todo mundo.
  useEffect(() => {
    if (sessao === undefined || autenticado) return
    api.saude().then(definirSaude).catch(() => {})
  }, [sessao, autenticado])
  const pausado = saude?.pausado === true

  // Cada sinal usa o limiar que o SERVIDOR mandou — é o mesmo que decide o 503
  // em `/saude`. Sem o limiar no payload, a tela ficaria verde com o disco em
  // 95% até alguém lembrar de atualizar o número nos dois lugares. A conta em
  // si mora em `saude-dados.js`, onde tem teste.
  const discoOk = discoSaudavel(saude?.disco)
  const executorOk = executorSaudavel(saude?.executor)
  const bundleVelho = bundleDesatualizado(VERSAO_BUNDLE, saude?.versao)

  // Três estados, e cada um tem um motivo de existir:
  //   - `undefined`: ainda perguntando. Mostrar o login aqui o faria PISCAR a
  //     cada carga de página de quem já entrou pelo "lembrar-me".
  //   - não autenticado: só o login, e nada mais é montado — nenhum componente
  //     chega a chamar a API e tomar 401.
  //   - autenticado: o sistema.
  if (sessao === undefined) {
    return (
      <div className="min-h-screen grid place-items-center text-sm text-zinc-500">
        Carregando…
      </div>
    )
  }

  if (!autenticado) {
    return (
      <div className="min-h-screen grid place-items-center p-4">
        <div className="w-full max-w-sm space-y-6">
          <div className="flex items-center justify-center gap-2.5">
            <div className="p-2 bg-indigo-500/10 border border-indigo-500/20 rounded-lg text-indigo-400">
              <Wrench className="w-5 h-5" aria-hidden="true" />
            </div>
            <h1 className="text-lg font-bold tracking-tight">Automações Chamados OTRS</h1>
          </div>
          {saidaIncompleta && (
            <Aviso tom="erro" icone={AlertTriangle}>
              Não consegui encerrar a sessão no servidor — ela pode continuar
              valendo neste navegador. Tente sair de novo ou feche o navegador.
            </Aviso>
          )}
          {pausado && <AvisoPausa />}
          <Login haUsuarios={sessao.ha_usuarios !== false}
                 aoEntrar={() => { definirSaidaIncompleta(false); perguntarQuemSou() }} />
        </div>
      </div>
    )
  }

  const ehAdmin = sessao.papel === 'admin'
  // A aba escolhida pode não ser deste papel (o admin saiu e um usuário comum
  // entrou na mesma tela): mostra-se a primeira que ele pode ver.
  const abaMostrada = abaEfetiva(aba, ABAS, papel)

  // Os chamados que o /saude diz estarem sem aviso. Vem do próprio retrato de
  // saúde, então a lista já chega filtrada pela janela de 24h — a tela não
  // recalcula nada.
  const semAviso = chamadosSemAviso(saude)

  async function reconhecer(chamado) {
    definirReconhecendo(chamado)
    definirErroReconhecer(null)
    try {
      await api.reconhecerSemAviso(chamado, sessao.usuario)
      // Relê o /saude em vez de riscar o item na mão: o alerta é DERIVADO do
      // banco, e a única prova de que ele saiu é o servidor deixar de reportá-lo.
      atualizarCabecalho()
    } catch (e) {
      definirErroReconhecer(e.message)
    } finally {
      definirReconhecendo(null)
    }
  }

  return (
    <div className="min-h-screen p-4 md:p-6">
      <div className="max-w-6xl mx-auto space-y-6">
        <header className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2.5 flex-wrap">
              <div className="w-10 h-10 grid place-items-center bg-indigo-500/10 rounded-xl text-indigo-300">
                <Wrench className="w-5 h-5" aria-hidden="true" />
              </div>
              <h1 className="text-lg font-semibold tracking-tight">Automações Chamados OTRS</h1>
              {/* A versão vem de `/saude`, que é a versão da API rodando de
                  verdade — não um número escrito no bundle, que ficaria para
                  trás no dia em que só o back subisse. */}
              {saude?.versao && (
                <span className="text-[11px] bg-zinc-900 text-zinc-400 font-mono px-1.5 py-0.5
                                 rounded-md">v{saude.versao}</span>
              )}
            </div>
            <p className="text-xs text-zinc-400 mt-1.5 pl-1 flex items-center gap-1.5">
              {ehAdmin
                ? <ShieldCheck className="w-3.5 h-3.5 text-indigo-400" aria-hidden="true" />
                : <User className="w-3.5 h-3.5 text-zinc-500" aria-hidden="true" />}
              <span>
                Conectado como <strong className="text-zinc-200">{sessao.usuario}</strong>
                {ehAdmin && <span className="text-zinc-500"> (administrador)</span>}
              </span>
              <span className="text-zinc-700">•</span>
              <button onClick={sair}
                      className="text-indigo-400 hover:text-indigo-300 hover:underline">
                Sair
              </button>
            </p>
          </div>

          {saude && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {/* Um sinal por assunto: qual está vermelho já diz onde olhar, o
                  que a linha única não dizia. Cada limiar é o do servidor (vem
                  no próprio payload), nunca um número repetido aqui. */}
              <SinalDeSaude ok={saude.ok} icone={Activity}
                            titulo={saude.ok ? 'Nenhum problema detectado' : saude.problemas?.join(' · ')}>
                {saude.ok ? 'Sistema saudável' : 'Sistema com problema'}
              </SinalDeSaude>
              <SinalDeSaude ok={discoOk} icone={HardDrive} titulo={saude.disco
                ? `${saude.disco.livre_gb} GB livres de ${saude.disco.total_gb} GB` : ''}>
                Disco: <strong className="text-zinc-100">{saude.disco?.percentual ?? '—'}%</strong>
              </SinalDeSaude>
              <SinalDeSaude ok={executorOk} icone={Cpu} titulo={saude.executor?.ultimo_sinal
                ? `Último sinal em ${new Date(saude.executor.ultimo_sinal).toLocaleString('pt-BR')}`
                : 'O executor nunca deu sinal de vida'}>
                Executor {executorOk ? 'ativo' : 'parado'}
              </SinalDeSaude>
            </div>
          )}
        </header>

        {pausado && <AvisoPausa />}

        {saude && !saude.ok && saude.problemas?.length > 0 && (
          <Aviso tom="erro" icone={AlertTriangle}>
            <div className="space-y-2">
              <div>{saude.problemas.join(' · ')}</div>
              {/* Só o alerta de "criado sem avisar ninguém" ganha botão, e só
                  para admin. Os outros cinco motivos de 503 (disco, executor,
                  fila, execução que falhou, backup) se resolvem no servidor —
                  botão ali seria esconder o problema, não tratá-lo. Este é
                  diferente: o supervisor pode ter sido avisado por telefone, e
                  sem esta saída o operador aprenderia a conviver com o painel
                  vermelho. Alarme a que as pessoas se acostumam deixa de ser
                  alarme. */}
              {ehAdmin && semAviso.map((chamado) => (
                <div key={chamado} className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-zinc-400">
                    Chamado {chamado} já foi comunicado por fora?
                  </span>
                  <Botao variante="secundario" tamanho="sm"
                         disabled={reconhecendo === chamado}
                         onClick={() => reconhecer(chamado)}>
                    {reconhecendo === chamado ? 'Registrando…' : 'Marcar como avisado'}
                  </Botao>
                </div>
              ))}
              {erroReconhecer && (
                <div className="text-xs text-rose-300">{erroReconhecer}</div>
              )}
            </div>
          </Aviso>
        )}

        {/* O deploy que esquece o `npm run build` era invisível: a versão no
            cabeçalho vem da API e continuava certa com o front velho na tela. */}
        {bundleVelho && (
          <Aviso tom="erro" icone={AlertTriangle}>
            Esta página é a v{VERSAO_BUNDLE} e a API é a v{saude.versao} — o bundle
            do front não foi atualizado no último deploy. Recarregue; se persistir,
            falta enviar o <code className="font-mono text-rose-300">web/dist</code>.
          </Aviso>
        )}

        {/* Segmentos em vez de abas sublinhadas: a aba ativa vira uma peça
            erguida dentro do trilho, que se lê de longe no celular — o
            sublinhado de 2px sumia na tela pequena. */}
        <nav className="flex gap-1 overflow-x-auto text-sm p-1 bg-zinc-900/60 rounded-xl
                        shadow-[inset_0_0_0_1px_rgba(255,255,255,0.05)]"
             aria-label="Seções do sistema">
          {abasVisiveis(ABAS, papel).map(({ id, rotulo, icone: Icone }) => {
            const ativa = abaMostrada === id
            const contagem = id === 'agendados' ? qtdAgendados : null
            const pedidos = id === 'agendados' && ehAdmin ? qtdPedidos : 0
            return (
              <button key={id} onClick={() => definirAba(id)}
                      aria-current={ativa ? 'page' : undefined}
                      className={`flex items-center gap-2 px-3.5 py-2.5 rounded-lg whitespace-nowrap
                                  font-medium transition-colors duration-150 ease-out ${ativa
                        ? 'bg-zinc-800 text-zinc-50 shadow-[0_1px_2px_rgba(0,0,0,0.4)]'
                        : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-800/40'}`}>
                <Icone className={`w-4 h-4 ${ativa ? 'text-indigo-300' : ''}`} aria-hidden="true" />
                {rotulo}
                {contagem ? (
                  <span className="bg-indigo-500/15 text-indigo-300
                                   text-xs px-2 py-0.5 rounded-full font-semibold tabular-nums">
                    {contagem}
                  </span>
                ) : null}
                {pedidos > 0 && (
                  <span className="bg-amber-500/15 text-amber-300 text-xs px-2 py-0.5 rounded-full
                                   font-semibold tabular-nums"
                        title={`${pedidos} pedido(s) aguardando sua aprovação`}>
                    {pedidos} p/ aprovar
                  </span>
                )}
              </button>
            )
          })}
        </nav>

        {/* `<main>` não é enfeite semântico: é o ponto de referência que leitor de
            tela usa para pular direto ao conteúdo, sem reler cabeçalho e abas a
            cada troca. Era a segunda falha de acessibilidade apontada. */}
        <main className="space-y-5">
          {/* Pausado, o OTRS sai do formulário: a API recusaria o envio, e
              deixar alguém preencher tudo para só então ouvir "não" é pior.
              Desde a v1.67.0 a pausa é SÓ do OTRS — a Troca de Postes segue
              oferecendo a Uai Telecom (FlowISP), e é o `Formulario` que
              filtra as empresas. Notificações e Mutirões são só do OTRS. */}
          {pausado && abaMostrada === 'notificacoes' && (
            <Vazio>A abertura de chamados está pausada.</Vazio>
          )}
          {abaMostrada === 'formulario' && (
            // `key` muda com a pausa: o formulário remonta e reescolhe a empresa
            // em vez de herdar uma do OTRS escolhida antes de pausar.
            <Formulario key={pausado ? 'formulario-pausado' : 'formulario'}
                        aoMudarAgendamentos={atualizarCabecalho} pausado={pausado} />
          )}
          {/* Mesmo componente, outro conjunto de tipos: Agendados e Histórico
              continuam cuidando dos dois fluxos, sem tela nova para nenhum. */}
          {abaMostrada === 'notificacoes' && !pausado && (
            <Formulario key="notificacoes" aoMudarAgendamentos={atualizarCabecalho}
                        tiposOferecidos={TIPOS_DA_ABA_NOTIFICACOES} />
          )}
          {abaMostrada === 'agendados' && <Agendados aoMudar={atualizarCabecalho} ehAdmin={ehAdmin} />}
          {abaMostrada === 'historico' && <Historico />}
          {abaMostrada === 'fechamento' && <Fechamento />}
          {abaMostrada === 'config' && <Configuracoes sessao={sessao} />}
          {abaMostrada === 'changelog' && <Changelog />}
        </main>
      </div>
    </div>
  )
}
