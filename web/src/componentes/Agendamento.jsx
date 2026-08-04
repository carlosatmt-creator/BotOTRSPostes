import { useEffect, useState } from 'react'
import { HORARIO_PADRAO } from '../api.js'

const AGORA = () => new Date()
const brData = (d) => d.toLocaleDateString('pt-BR')
const brDataHora = (d) => `${brData(d)} às ${d.toTimeString().slice(0, 5)}`

/** Mesma regra de `descrever_distancia_da_obra` no núcleo. */
function distanciaDaObra(dataAg, dataObra) {
  const dia = 24 * 60 * 60 * 1000
  const so = (s) => { const d = new Date(`${s}T00:00:00`); return d.getTime() }
  const dias = Math.round((so(dataObra) - so(dataAg)) / dia)
  if (dias > 0) return `D-${dias}`
  if (dias === 0) return 'no mesmo dia'
  return `D+${Math.abs(dias)}`
}

/** D-1 da obra, em ISO (yyyy-mm-dd). */
function diaAnterior(dataObraIso) {
  const d = new Date(`${dataObraIso}T00:00:00`)
  d.setDate(d.getDate() - 1)
  return d.toISOString().slice(0, 10)
}

/**
 * Escolha de quando criar o chamado.
 *
 * Reproduz o comportamento da tela Streamlit, que já estava afinado com o uso
 * real: sugere **D-1 da obra na hora lida do campo Horário**, deixa os dois
 * campos editáveis e diz de onde veio a sugestão — o operador precisa saber
 * quando a hora foi um chute (texto ilegível → padrão) e quando saiu mesmo da
 * notificação.
 *
 * A sugestão só é reaplicada quando a data da obra ou o horário mudam. Sem
 * isso, editar a hora à mão seria desfeito na renderização seguinte.
 */
export default function Agendamento({
  agendar, definirAgendar, dataObra, horarioTexto, horarioLido,
  dataAg, definirDataAg, horaAg, definirHoraAg,
}) {
  const [assinatura, definirAssinatura] = useState('')

  useEffect(() => {
    // `horarioLido` entra na assinatura de propósito. Ele chega da API depois
    // do texto ser digitado (debounce + requisição); sem ele aqui, a sugestão
    // era aplicada com o valor ainda nulo e travava no padrão 07:00, mesmo com
    // a dica logo abaixo dizendo que a notificação trazia outra hora.
    // Reaplicar não atrapalha a edição manual: `horarioLido` só muda quando o
    // texto muda, e isso já invalidaria a assinatura de qualquer forma.
    const nova = `${dataObra}|${horarioTexto}|${horarioLido || ''}`
    if (nova === assinatura) return
    definirAssinatura(nova)
    definirDataAg(diaAnterior(dataObra))
    definirHoraAg(horarioLido || HORARIO_PADRAO)
  }, [dataObra, horarioTexto, horarioLido, assinatura, definirDataAg, definirHoraAg])

  const quando = dataAg && horaAg ? new Date(`${dataAg}T${horaAg}`) : null
  const noPassado = quando && quando <= AGORA()
  const depoisDaObra = dataAg > dataObra

  return (
    <div className="campo">
      <label>Quando criar o chamado:</label>
      <div className="opcoes">
        <label className="checkbox">
          <input type="radio" name="quando" checked={!agendar} onChange={() => definirAgendar(false)} />
          ▶️ Criar chamado agora
        </label>
        <label className="checkbox">
          <input type="radio" name="quando" checked={agendar} onChange={() => definirAgendar(true)} />
          🗓️ Agendar chamado
        </label>
      </div>

      {agendar && (
        <>
          <div className="linha" style={{ marginTop: '.7rem' }}>
            <div className="campo">
              <label htmlFor="ag-data">Data do agendamento:</label>
              <input id="ag-data" type="date" value={dataAg}
                     onChange={(e) => definirDataAg(e.target.value)} />
            </div>
            <div className="campo">
              <label htmlFor="ag-hora">Hora do agendamento:</label>
              {/* step de 60s: o padrão do navegador esconde os minutos e
                  impediria gravar horas como 12:29, que aparecem nas
                  notificações. */}
              <input id="ag-hora" type="time" step="60" value={horaAg}
                     onChange={(e) => definirHoraAg(e.target.value)} />
            </div>
          </div>

          <div className="dica">
            {horarioLido
              ? <>⏰ Hora sugerida a partir do campo <strong>Horário</strong> (“{horarioTexto}” → {horarioLido}).</>
              : <>⏰ Não foi possível ler um horário em “{horarioTexto}” — sugerindo o
                 padrão <strong>{HORARIO_PADRAO}</strong>. Ajuste se precisar.</>}
          </div>

          {noPassado ? (
            <div className="aviso erro" style={{ marginTop: '.7rem' }}>
              ⛔ O agendamento está no passado ({brDataHora(quando)}). Escolha uma data e hora
              futuras — agora são {brDataHora(AGORA())}.
            </div>
          ) : (
            <>
              {depoisDaObra && (
                <div className="aviso info" style={{ marginTop: '.7rem' }}>
                  ⚠️ O agendamento ({brData(new Date(`${dataAg}T00:00:00`))}) cai <strong>depois</strong> da
                  troca de postes ({brData(new Date(`${dataObra}T00:00:00`))}). Dá para continuar, mas o
                  chamado nasceria com a obra já realizada.
                </div>
              )}
              {quando && (
                <div className="aviso azul" style={{ marginTop: '.7rem' }}>
                  📅 Chamado será criado em <strong>{brDataHora(quando)}</strong>{' '}
                  ({distanciaDaObra(dataAg, dataObra)} da troca de postes em{' '}
                  {brData(new Date(`${dataObra}T00:00:00`))}).
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  )
}

export { distanciaDaObra, diaAnterior }
