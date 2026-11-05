/**
 * Primitivos visuais compartilhados (v1.47.0).
 *
 * Existe para o Tailwind não virar copiar-e-colar: sem isto, as mesmas oito
 * classes de um `<input>` apareceriam em cada um dos ~40 campos da interface,
 * e mudar a cor de foco seria caçar ocorrência por ocorrência. Aqui a decisão
 * mora num lugar só.
 *
 * Nenhum destes componentes tem estado ou lógica de negócio — são molduras.
 * Toda a lógica continua nos componentes de tela, exatamente onde estava.
 */

import { Loader2, X } from 'lucide-react'

// --- classes reaproveitadas por campos de formulário -----------------------
// Exportadas como string (e não só como componente) porque alguns campos
// precisam de props que não vale a pena repassar uma a uma — `<select>` com
// filhos dinâmicos, por exemplo.
export const CAMPO = 'w-full bg-zinc-950 border border-zinc-700/80 rounded-lg ' +
  'px-3 py-2.5 text-sm text-zinc-200 placeholder:text-zinc-600 ' +
  'focus:outline-none focus:ring-2 focus:ring-indigo-500/50 focus:border-indigo-500 ' +
  'disabled:opacity-50 disabled:cursor-not-allowed transition-colors'

export const ROTULO = 'block text-sm text-zinc-300 font-medium mb-1.5'

export const DICA = 'text-xs text-zinc-500 mt-1.5 leading-relaxed'

// `accent-indigo-500` pinta o próprio controle nativo: dá o visual da marca
// sem recriar um checkbox falso, que quebraria teclado e leitor de tela.
export const MARCADOR = 'w-4 h-4 accent-indigo-500 rounded cursor-pointer'

export function Rotulo({ htmlFor, children, className = '' }) {
  return <label htmlFor={htmlFor} className={`${ROTULO} ${className}`}>{children}</label>
}

export function Campo({ children, className = '' }) {
  return <div className={className}>{children}</div>
}

/** Linha de campos que vira coluna no celular. */
export function Linha({ children, colunas = 2, className = '' }) {
  const grade = colunas === 3 ? 'md:grid-cols-3' : 'md:grid-cols-2'
  return <div className={`grid grid-cols-1 ${grade} gap-4 ${className}`}>{children}</div>
}

/** Caixa com barra de checkbox alinhada ao rodapé de um campo vizinho. */
export function CaixaDeMarcar({ checked, onChange, children, id, className = '' }) {
  return (
    <label htmlFor={id}
           className={`flex items-center gap-2.5 text-sm text-zinc-300 hover:text-zinc-100 cursor-pointer ${className}`}>
      <input id={id} type="checkbox" className={MARCADOR} checked={checked} onChange={onChange} />
      {children}
    </label>
  )
}

// --- cartão ----------------------------------------------------------------
// --- superfície --------------------------------------------------------------
// Sombra translúcida + um anel de 1px quase invisível, no lugar da borda sólida
// (v1.57.0). A borda zinc-800 sobre fundo zinc-950 desenhava uma caixa em volta
// de tudo, e com cartão dentro de aba dentro de cabeçalho a tela virava grade.
// O anel segura o contorno onde a sombra some (fundo escuro), sem pesar.
export const SUPERFICIE = 'bg-zinc-900 rounded-2xl ' +
  'shadow-[0_0_0_1px_rgba(255,255,255,0.05),0_12px_32px_rgba(0,0,0,0.35)]'

export function Cartao({ icone: Icone, titulo, children, acao = null, className = '' }) {
  return (
    <section className={`${SUPERFICIE} p-5 ${className}`}>
      {titulo && (
        <div className="flex items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-2 min-w-0">
            {Icone && <Icone className="w-4 h-4 text-indigo-400 shrink-0" aria-hidden="true" />}
            <h2 className="font-semibold text-zinc-100 text-[15px] truncate">{titulo}</h2>
          </div>
          {acao}
        </div>
      )}
      {children}
    </section>
  )
}

// --- botões ----------------------------------------------------------------
const BASE_BOTAO = 'inline-flex items-center justify-center gap-2 rounded-lg font-medium ' +
  'transition-colors disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap'

const VARIANTES = {
  primario: 'bg-indigo-600 hover:bg-indigo-500 text-white',
  secundario: 'bg-zinc-800 hover:bg-zinc-700 text-zinc-200',
  perigo: 'bg-rose-500/10 hover:bg-rose-500/20 text-rose-300',
  fantasma: 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/60',
}

// Alturas mínimas de toque: 40px no `sm` (era ~32px), porque a equipe abre a
// aba Agendados no celular e "Cancelar" ficava colado no "Remarcar".
const TAMANHOS = {
  sm: 'text-[13px] px-3.5 py-2 min-h-10',
  md: 'text-sm px-4 py-2.5 min-h-11',
  lg: 'text-sm px-6 py-3 min-h-12',
}

// `type="button"` como PADRÃO, e não como detalhe: o padrão do HTML é
// `submit`, então qualquer `<Botao>` colocado dentro de um `<form>` sem dizer o
// tipo enviaria o formulário ao ser clicado — um "Acrescentar linha" viraria um
// "Salvar". Quem quer submeter passa `type="submit"`, e o spread abaixo, por
// vir depois, continua vencendo.
export function Botao({ variante = 'secundario', tamanho = 'md', icone: Icone,
                        children, className = '', ...props }) {
  return (
    <button type="button"
            className={`${BASE_BOTAO} ${VARIANTES[variante]} ${TAMANHOS[tamanho]} ${className}`}
            {...props}>
      {Icone && <Icone className={tamanho === 'sm' ? 'w-3.5 h-3.5' : 'w-4 h-4'} aria-hidden="true" />}
      {children}
    </button>
  )
}

// --- selos de estado -------------------------------------------------------
// A cor É a informação aqui: quem varre a tabela precisa achar o vermelho sem
// ler. Por isso cada tom é semântico e nenhum deles é o índigo da marca, que
// significa "ação", não "estado".
const TONS = {
  neutro: 'bg-zinc-800 text-zinc-300',
  ok: 'bg-emerald-500/10 text-emerald-300',
  aviso: 'bg-amber-500/10 text-amber-300',
  erro: 'bg-rose-500/10 text-rose-300',
  info: 'bg-indigo-500/10 text-indigo-300',
}

export function Selo({ tom = 'neutro', icone: Icone, children, className = '' }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full ` +
                     `px-2.5 py-1 text-xs font-medium ${TONS[tom]} ${className}`}>
      {Icone && <Icone className="w-3 h-3 shrink-0" aria-hidden="true" />}
      {children}
    </span>
  )
}

// --- avisos ----------------------------------------------------------------
const AVISOS = {
  erro: 'bg-rose-500/10 border-rose-500/30 text-rose-200',
  ok: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-200',
  info: 'bg-indigo-500/10 border-indigo-500/30 text-indigo-200',
}

export function Aviso({ tom = 'info', icone: Icone, children, className = '' }) {
  return (
    <div role={tom === 'erro' ? 'alert' : 'status'}
         className={`flex items-start gap-2.5 border rounded-lg px-4 py-3 text-sm ` +
                    `leading-relaxed ${AVISOS[tom]} ${className}`}>
      {Icone && <Icone className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

// --- tabela ----------------------------------------------------------------
/** Envelope com rolagem horizontal PRÓPRIA: sem isto a página inteira rola
 *  de lado no celular por causa de uma tabela larga. */
export function Tabela({ children, className = '' }) {
  return (
    <div className={`${SUPERFICIE} overflow-hidden ${className}`}>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs text-zinc-300">{children}</table>
      </div>
    </div>
  )
}

export const CABECALHO_TABELA = 'bg-zinc-950/40 text-zinc-400 border-b border-white/5'
export const TH = 'p-3 font-medium whitespace-nowrap'
export const TD = 'p-3 align-top'
export const CORPO_TABELA = 'divide-y divide-white/5'
export const LINHA_TABELA = 'hover:bg-zinc-800/30 transition-colors'

/** Número de chamado: monoespaçado e tabular para as colunas alinharem. */
export function NumeroChamado({ children, href, className = '' }) {
  const classe = `font-mono tabular-nums text-indigo-400 ${className}`
  if (!href) return <span className={classe}>{children}</span>
  return (
    <a href={href} target="_blank" rel="noreferrer"
       className={`${classe} hover:text-indigo-300 hover:underline`}>{children}</a>
  )
}

/**
 * Barra de progresso.
 *
 * Sem `valor`/`total` ela fica INDETERMINADA — uma faixa que percorre o
 * trilho. É o modo honesto quando não se sabe a porcentagem: o robô relata
 * passos ("dividindo o artigo"), não percentuais, e inventar um número que
 * anda sozinho seria mentir sobre o que o sistema sabe.
 *
 * Com os dois, vira uma barra de verdade e mostra "4 de 12".
 */
export function Progresso({ valor = null, total = null, rotulo = null }) {
  const determinada = Number.isFinite(valor) && Number.isFinite(total) && total > 0
  const pct = determinada ? Math.min(100, Math.round((valor / total) * 100)) : null

  return (
    <div className="space-y-1.5">
      {(rotulo || determinada) && (
        <div className="flex items-center justify-between text-xs text-zinc-400">
          <span>{rotulo}</span>
          {determinada && (
            <span className="tabular-nums font-mono text-zinc-300">
              {valor} de {total}
            </span>
          )}
        </div>
      )}
      <div className="h-1.5 w-full rounded-full bg-zinc-800 overflow-hidden"
           role="progressbar"
           aria-valuenow={determinada ? valor : undefined}
           aria-valuemin={determinada ? 0 : undefined}
           aria-valuemax={determinada ? total : undefined}
           aria-label={rotulo || 'Progresso'}>
        {determinada ? (
          <div className="h-full rounded-full bg-indigo-500 transition-[width] duration-500 ease-out"
               style={{ width: `${pct}%` }} />
        ) : (
          // `w-1/3` + translate: a faixa percorre o trilho sem fim. O keyframe
          // vive no estilos.css porque o Tailwind não tem um equivalente.
          <div className="h-full w-1/3 rounded-full bg-indigo-500 animate-[correr_1.4s_ease-in-out_infinite]" />
        )}
      </div>
    </div>
  )
}

/** Ícone que gira. Existe para o "aguardando" não parecer congelado — um
 *  círculo estático ao lado de "aguardando" lê-se como travado. */
export function Girando({ className = 'w-4 h-4' }) {
  return <Loader2 className={`${className} animate-spin`} aria-hidden="true" />
}

/**
 * Tabela de linhas editáveis — supervisores, cidades, exceções.
 *
 * As três telas de Configurações repetiam a mesma moldura: envelope com
 * rolagem, cabeçalho e corpo. Coluna com rótulo vazio vira `sr-only`: um
 * `<th>` mudo é lido como "coluna em branco" por leitor de tela, o que não
 * ajuda ninguém.
 */
export function TabelaEditavel({ colunas, children }) {
  return (
    <div className="rounded-xl overflow-hidden shadow-[0_0_0_1px_rgba(255,255,255,0.06)]">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs text-zinc-300">
          <thead className={CABECALHO_TABELA}>
            <tr>
              {colunas.map((c, i) => (
                <th key={i} className={c ? TH : `${TH} w-10`}>
                  {c || <span className="sr-only">Remover</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className={CORPO_TABELA}>{children}</tbody>
        </table>
      </div>
    </div>
  )
}

/** Botão de remover uma linha. O `rotulo` vai para o leitor de tela dizendo
 *  O QUE some — um "×" sozinho é mudo e some sem aviso. */
export function BotaoRemover({ rotulo, onClick }) {
  return (
    <button type="button" onClick={onClick} aria-label={`Remover ${rotulo}`}
            className="p-1.5 rounded-lg text-zinc-500 hover:text-rose-400
                       hover:bg-rose-500/10 transition-colors">
      <X className="w-4 h-4" aria-hidden="true" />
    </button>
  )
}

export function Vazio({ children }) {
  return <div className="text-center text-sm text-zinc-500 py-10">{children}</div>
}
