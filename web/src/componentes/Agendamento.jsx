import { useEffect, useState } from 'react'
import { HORARIO_PADRAO } from '../api.js'
import { AlertTriangle, CalendarCheck, CalendarClock, Clock, Play, Ban } from 'lucide-react'
import { Aviso, CAMPO, DICA, Linha, MARCADOR, ROTULO, Rotulo } from '../ui.jsx'

const AGORA = () => new Date()
const brData = (d) => d.toLocaleDateString('pt-BR')
const brDataHora = (d) => `${brData(d)} às ${d.toTimeString().slice(0, 5)}`

/** Mesma regra de `descrever_distancia_da_obra` no núcleo. */
function distanciaDaObra(dataAg, dataObra) {
  const dia = 24 * 60 * 60 * 1000
  const so = (s) => { const d = new Date(`${s}T00:00:00`); return d.getTime() }
  const dias = Math.round((so(dataObra) - so(dataAg)) / dia)
  // Data vazia ou ilegível: `dias` vira NaN e as comparações abaixo seriam
  // todas falsas, escrevendo "D+NaN" na tela. Melhor não afirmar distância
  // nenhuma do que afirmar um disparate.
  if (!Number.isFinite(dias)) return 'distância indefinida'
  if (dias > 0) return `D-${dias}`
  if (dias === 0) return 'no mesmo dia'
  return `D+${Math.abs(dias)}`
}

/**
 * D-1 da obra, em ISO (yyyy-mm-dd).
 *
 * Devolve `''` para data ausente ou ilegível — e isso NÃO é preciosismo: o
 * campo de data é apagável (o próprio controle do navegador tem o botão), e
 * `dataObra` vazio fazia `new Date('T00:00:00')` virar Invalid Date. O
 * `toISOString()` seguinte lançava RangeError DENTRO do efeito, sem nenhum
 * error boundary acima — a tela inteira sumia e o operador perdia o
 * formulário preenchido.
 *
 * Os componentes vêm do calendário LOCAL, e não de `toISOString()`: aquele
 * converte para UTC e, em fuso positivo, devolveria um dia a menos.
 */
function diaAnterior(dataObraIso) {
  const d = new Date(`${dataObraIso}T00:00:00`)
  if (Number.isNaN(d.getTime())) return ''
  d.setDate(d.getDate() - 1)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/**
 * Escolha de quando criar o chamado.
 *
 * Reproduz o comportamento afinado com o uso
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

  const bruto = dataAg && horaAg ? new Date(`${dataAg}T${horaAg}`) : null
  // Guarda de borda: com os dois campos preenchidos, `<input type="date">` e
  // `<input type="time">` só entregam valores que o `Date` entende, então hoje
  // isto não dispara. Fica porque o dia em que `dataAg`/`horaAg` vierem de
  // outra fonte (rascunho salvo, URL, colagem) um "Invalid Date" apareceria
  // impresso no aviso "Chamado será criado em…" via `brDataHora`. O aviso de
  // passado NÃO é afetado: comparação com Invalid Date é sempre falsa.
  const quando = bruto && !Number.isNaN(bruto.getTime()) ? bruto : null
  const noPassado = quando && quando <= AGORA()
  const depoisDaObra = !!dataObra && !!dataAg && dataAg > dataObra

  return (
    <div className="pt-4 border-t border-zinc-800/60">
      <span className={ROTULO}>Quando criar o chamado</span>
      <div className="flex flex-wrap gap-x-8 gap-y-3">
        <label className="flex items-center gap-2 text-sm text-zinc-300 hover:text-zinc-100 cursor-pointer">
          <input type="radio" name="quando" className={MARCADOR}
                 checked={!agendar} onChange={() => definirAgendar(false)} />
          <Play className="w-4 h-4 text-indigo-400" aria-hidden="true" />
          Criar chamado agora
        </label>
        <label className="flex items-center gap-2 text-sm text-zinc-300 hover:text-zinc-100 cursor-pointer">
          <input type="radio" name="quando" className={MARCADOR}
                 checked={agendar} onChange={() => definirAgendar(true)} />
          <CalendarClock className="w-4 h-4 text-indigo-400" aria-hidden="true" />
          Agendar chamado
        </label>
      </div>

      {agendar && (
        <div className="mt-4 space-y-3">
          <Linha>
            <div>
              <Rotulo htmlFor="ag-data">Data do agendamento</Rotulo>
              <input id="ag-data" type="date" className={CAMPO} value={dataAg}
                     onChange={(e) => definirDataAg(e.target.value)} />
            </div>
            <div>
              <Rotulo htmlFor="ag-hora">Hora do agendamento</Rotulo>
              {/* step de 60s: o padrão do navegador esconde os minutos e
                  impediria gravar horas como 12:29, que aparecem nas
                  notificações. */}
              <input id="ag-hora" type="time" step="60" className={CAMPO} value={horaAg}
                     onChange={(e) => definirHoraAg(e.target.value)} />
            </div>
          </Linha>

          <p className={`${DICA} flex items-start gap-1.5`}>
            <Clock className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
            <span>
              {horarioLido
                ? <>Hora sugerida a partir do campo <strong className="text-zinc-300">Horário</strong>{' '}
                   (“{horarioTexto}” → {horarioLido}).</>
                : <>Não foi possível ler um horário em “{horarioTexto}” — sugerindo o
                   padrão <strong className="text-zinc-300">{HORARIO_PADRAO}</strong>. Ajuste se precisar.</>}
            </span>
          </p>

          {noPassado ? (
            <Aviso tom="erro" icone={Ban}>
              O agendamento está no passado ({brDataHora(quando)}). Escolha uma data e
              hora futuras — agora são {brDataHora(AGORA())}.
            </Aviso>
          ) : (
            <>
              {depoisDaObra && (
                <Aviso tom="info" icone={AlertTriangle}>
                  O agendamento ({brData(new Date(`${dataAg}T00:00:00`))}) cai{' '}
                  <strong className="font-semibold">depois</strong> da troca de postes
                  ({brData(new Date(`${dataObra}T00:00:00`))}). Dá para continuar, mas o
                  chamado nasceria com a obra já realizada.
                </Aviso>
              )}
              {quando && dataObra && (
                <Aviso tom="info" icone={CalendarCheck}>
                  Chamado será criado em{' '}
                  <strong className="font-semibold">{brDataHora(quando)}</strong>{' '}
                  ({distanciaDaObra(dataAg, dataObra)} da troca de postes em{' '}
                  {brData(new Date(`${dataObra}T00:00:00`))}).
                </Aviso>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

export { distanciaDaObra, diaAnterior }
