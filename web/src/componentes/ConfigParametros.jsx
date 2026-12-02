import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { NUMERICOS, montarParametros } from '../parametros-dados.js'
import { AlertCircle, CheckCircle2, Hourglass, KeyRound, ListTodo, Lock, Save,
         ShieldAlert } from 'lucide-react'
import { Aviso, Botao, CAMPO, CaixaDeMarcar, Cartao, DICA, Linha, Rotulo,
         Vazio } from '../ui.jsx'

export default function ConfigParametros({ senhaEmTextoPuro, aoProteger }) {
  const [config, definirConfig] = useState(null)
  const [senhaOtrs, definirSenhaOtrs] = useState('')
  const [senhaFlowisp, definirSenhaFlowisp] = useState('')
  const [erro, definirErro] = useState(null)
  const [ok, definirOk] = useState(null)
  const [salvando, definirSalvando] = useState(false)

  useEffect(() => {
    api.lerConfig().then(definirConfig).catch((e) => definirErro(e.message))
  }, [])

  const mudar = (chave, valor) => definirConfig((c) => ({ ...c, [chave]: valor }))

  async function salvar() {
    definirErro(null); definirOk(null); definirSalvando(true)
    const enviar = montarParametros(config, senhaOtrs, senhaFlowisp)

    try {
      const r = await api.gravarConfig(enviar)
      definirOk(`Gravado no .env: ${r.alteradas.join(', ')}. ${r.aviso}`)
      definirSenhaOtrs('')
      definirSenhaFlowisp('')
      // Relê para o "configurada: sim" acompanhar a senha recém-gravada.
      api.lerConfig().then(definirConfig).catch(() => {})
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirSalvando(false)
    }
  }

  async function proteger() {
    try {
      const r = await api.protegerSenha()
      definirOk(r.mensagem)
      if (r.convertida) aoProteger?.()
    } catch (e) {
      definirErro(e.message)
    }
  }

  if (erro && !config) return <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>
  if (!config) return <Vazio>Carregando…</Vazio>

  return (
    <>
      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}
      {ok && <Aviso tom="ok" icone={CheckCircle2}>{ok}</Aviso>}

      {senhaEmTextoPuro && (
        <Aviso tom="info" icone={ShieldAlert}>
          <strong className="font-semibold">
            A senha deste painel está guardada em texto puro no <code
              className="font-mono text-xs">.env</code>.
          </strong>{' '}
          Quem tiver acesso ao servidor (ou a um backup do arquivo) consegue lê-la.
          Converter para hash não muda a senha que você digita.
          <div className="mt-3">
            <Botao variante="secundario" tamanho="sm" icone={KeyRound} onClick={proteger}>
              Proteger a senha atual com hash
            </Botao>
          </div>
        </Aviso>
      )}

      <Cartao icone={Lock} titulo="Credenciais do OTRS" className="space-y-4">
        <div>
          <Rotulo htmlFor="usuario">Usuário</Rotulo>
          <input id="usuario" className={CAMPO} value={config.USUARIO || ''}
                 onChange={(e) => mudar('USUARIO', e.target.value)} />
        </div>
        <div>
          <Rotulo htmlFor="senha-otrs">Nova senha do OTRS</Rotulo>
          <input id="senha-otrs" type="password" className={CAMPO} value={senhaOtrs}
                 autoComplete="new-password"
                 onChange={(e) => definirSenhaOtrs(e.target.value)} />
          <p className={DICA}>
            Deixe em branco para manter a atual. A senha salva nunca é reexibida —
            a API devolve apenas se existe uma configurada
            ({config.senha_configurada ? 'sim' : 'não'}).
          </p>
        </div>
        <div>
          <Rotulo htmlFor="url">URL do OTRS</Rotulo>
          <input id="url" className={CAMPO} value={config.URL_SISTEMA || ''}
                 onChange={(e) => mudar('URL_SISTEMA', e.target.value)} />
        </div>
      </Cartao>

      {/* A Uai Telecom (v1.67.0) recebe a tarefa no FlowISP, com a conta do
          dono do sistema — o mesmo arranjo da conta do OTRS acima. O endereço
          do FlowISP não se edita aqui: é nele que esta senha viaja. */}
      <Cartao icone={ListTodo} titulo="Credenciais do FlowISP (Uai Telecom)" className="space-y-4">
        <div>
          <Rotulo htmlFor="flowisp-email">E-mail</Rotulo>
          <input id="flowisp-email" type="email" className={CAMPO}
                 value={config.FLOWISP_EMAIL || ''} autoComplete="off"
                 onChange={(e) => mudar('FLOWISP_EMAIL', e.target.value)} />
        </div>
        <div>
          <Rotulo htmlFor="flowisp-senha">Nova senha do FlowISP</Rotulo>
          <input id="flowisp-senha" type="password" className={CAMPO} value={senhaFlowisp}
                 autoComplete="new-password"
                 onChange={(e) => definirSenhaFlowisp(e.target.value)} />
          <p className={DICA}>
            Deixe em branco para manter a atual
            ({config.flowisp_senha_configurada ? 'há uma configurada' : 'nenhuma configurada'}).
          </p>
        </div>
      </Cartao>

      <Cartao icone={Hourglass} titulo="Controle de fluxo e timeouts" className="space-y-4">
        <Linha>
          {NUMERICOS.map((chave) => (
            <div key={chave}>
              <Rotulo htmlFor={chave}>{chave.replaceAll('_', ' ').toLowerCase()}</Rotulo>
              <input id={chave} type="number" min="1" className={CAMPO}
                     value={config[chave] ?? ''}
                     onChange={(e) => mudar(chave, e.target.value)} />
            </div>
          ))}
        </Linha>
        <div>
          <CaixaDeMarcar id="headless" checked={!!config.MODO_HEADLESS}
                         onChange={(e) => mudar('MODO_HEADLESS', e.target.checked)}>
            Executar o Chrome em modo headless (sem interface gráfica)
          </CaixaDeMarcar>
          <p className={DICA}>
            Mantenha LIGADO no servidor: sem isso o Chrome não abre e toda execução falha.
          </p>
        </div>
      </Cartao>

      <div className="flex justify-end">
        <Botao variante="primario" tamanho="lg" icone={Save} onClick={salvar}
               disabled={salvando} className="w-full sm:w-auto">
          {salvando ? 'Gravando…' : 'Gravar alterações no .env'}
        </Botao>
      </div>
    </>
  )
}
