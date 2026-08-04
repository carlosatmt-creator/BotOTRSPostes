import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'

export default function Historico() {
  const [registros, definirRegistros] = useState([])
  const [busca, definirBusca] = useState('')
  const [filtro, definirFiltro] = useState('todos')
  const [carregando, definirCarregando] = useState(true)
  const [erro, definirErro] = useState(null)
  const [verificadoEm, definirVerificadoEm] = useState(null)

  useEffect(() => {
    Promise.all([api.historico(200), api.saude()])
      .then(([h, s]) => {
        definirRegistros(h)
        definirVerificadoEm(s?.status_otrs?.verificado_em || null)
      })
      .catch((e) => definirErro(e.message))
      .finally(() => definirCarregando(false))
  }, [])

  const visiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase()
    return registros.filter((r) => {
      if (filtro === 'abertos' && r.status_pai !== 'Aberto' && r.status_filho !== 'Aberto') return false
      if (filtro === 'fechados' && (r.status_pai === 'Aberto' || r.status_filho === 'Aberto')) return false
      if (!termo) return true
      return `${r.assunto} ${r.chamado_pai} ${r.chamado_filho}`.toLowerCase().includes(termo)
    })
  }, [registros, busca, filtro])

  const abertos = registros.filter((r) => r.status_pai === 'Aberto' || r.status_filho === 'Aberto').length

  if (carregando) return <div className="vazio">Carregando…</div>
  if (erro) return <div className="aviso erro">{erro}</div>

  return (
    <>
      <div className="cartao">
        <div className="linha">
          <div className="campo">
            <label htmlFor="busca">Buscar</label>
            <input id="busca" value={busca} placeholder="assunto ou número do chamado"
                   onChange={(e) => definirBusca(e.target.value)} />
          </div>
          <div className="campo">
            <label htmlFor="filtro">Mostrar</label>
            <select id="filtro" value={filtro} onChange={(e) => definirFiltro(e.target.value)}>
              <option value="todos">Todos</option>
              <option value="abertos">Só com chamado aberto</option>
              <option value="fechados">Só totalmente fechados</option>
            </select>
          </div>
        </div>
        <div className="dica" style={{ color: 'var(--texto-fraco)', fontSize: '.82rem' }}>
          {registros.length} solicitações · {abertos} com chamado aberto
          {verificadoEm && ` · status verificado no OTRS em ${new Date(verificadoEm).toLocaleString('pt-BR')}`}
          {/* A atualização é automática no executor: não há botão aqui de
              propósito — nada nesta tela aciona o robô. */}
        </div>
      </div>

      <div className="cartao rolagem">
        {visiveis.length === 0 ? (
          <div className="vazio">Nenhuma solicitação corresponde ao filtro.</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Criado em</th><th>Assunto</th>
                <th>Pai</th><th>Filho</th>
              </tr>
            </thead>
            <tbody>
              {visiveis.map((r, i) => (
                <tr key={`${r.chamado_pai}-${i}`}>
                  <td className="numero">{r.data_criacao}</td>
                  <td>{r.assunto}</td>
                  <td className="numero">
                    {r.chamado_pai || '—'}{' '}
                    {r.status_pai && (
                      <span className={`selo ${r.status_pai === 'Aberto' ? 'aberto' : 'fechado'}`}>
                        {r.status_pai}
                      </span>
                    )}
                  </td>
                  <td className="numero">
                    {r.chamado_filho || '—'}{' '}
                    {r.status_filho && (
                      <span className={`selo ${r.status_filho === 'Aberto' ? 'aberto' : 'fechado'}`}>
                        {r.status_filho}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  )
}
