import { MessageCircle, PauseCircle } from 'lucide-react'
import { LINK_WHATSAPP_CARLOS } from '../contato.js'
import { SUPERFICIE } from '../ui.jsx'

/**
 * Aviso de que a automação está pausada (v1.66.0), com o contato do
 * desenvolvedor. Aparece na tela de login e no topo do sistema quando o
 * `/saude` diz `pausado` — o `/saude` é rota livre, então até quem ainda não
 * entrou o vê. O texto é o pedido pelo dono do sistema em 16/11/2026.
 */
export default function AvisoPausa() {
  return (
    <section aria-label="Automação pausada"
             className={`${SUPERFICIE} p-5 space-y-3 shadow-[0_0_0_1px_rgba(251,191,36,0.25)]`}>
      <h2 className="flex items-center gap-2 text-[15px] font-semibold text-amber-200">
        <PauseCircle className="w-5 h-5 shrink-0" aria-hidden="true" />
        O Sistema de automação do OTRS está pausado
      </h2>
      <div className="text-sm text-zinc-300 leading-relaxed space-y-2">
        <p>
          Tivemos ganhos expressivos com a ferramenta, e ela será base de outros projetos.
        </p>
        <p>
          Caso tenham interesse, podemos reformular e apresentar um sistema novo que atenda
          às demandas. Para isso, entre em contato com o desenvolvedor{' '}
          <strong className="text-zinc-100">Carlos</strong>.
        </p>
      </div>
      <a href={LINK_WHATSAPP_CARLOS} target="_blank" rel="noopener noreferrer"
         className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium
                    bg-emerald-600 text-white hover:bg-emerald-500 transition-colors
                    focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-300">
        <MessageCircle className="w-4 h-4" aria-hidden="true" />
        Conversar com o Carlos no WhatsApp
      </a>
    </section>
  )
}
