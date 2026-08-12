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
export function Cartao({ icone: Icone, titulo, children, acao = null, className = '' }) {
  return (
    <section className={`bg-zinc-900 border border-zinc-800 rounded-xl p-5 ${className}`}>
      {titulo && (
        <div className="flex items-center justify-between gap-3 border-b border-zinc-800/80 pb-3 mb-4">
          <div className="flex items-center gap-2 min-w-0">
            {Icone && <Icone className="w-4 h-4 text-indigo-400 shrink-0" aria-hidden="true" />}
            <h2 className="font-semibold text-zinc-100 text-sm truncate">{titulo}</h2>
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
  primario: 'bg-indigo-600 hover:bg-indigo-500 text-white shadow-lg shadow-indigo-600/20',
  secundario: 'bg-zinc-800 hover:bg-zinc-700 text-zinc-200 border border-zinc-700',
  perigo: 'bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 border border-rose-500/25',
  fantasma: 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/60',
}

const TAMANHOS = {
  sm: 'text-xs px-3 py-2',
  md: 'text-sm px-4 py-2.5',
  lg: 'text-sm px-6 py-3',
}

export function Botao({ variante = 'secundario', tamanho = 'md', icone: Icone,
                        children, className = '', ...props }) {
  return (
    <button className={`${BASE_BOTAO} ${VARIANTES[variante]} ${TAMANHOS[tamanho]} ${className}`}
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
  neutro: 'bg-zinc-800 text-zinc-300 border-zinc-700',
  ok: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25',
  aviso: 'bg-amber-500/10 text-amber-400 border-amber-500/25',
  erro: 'bg-rose-500/10 text-rose-400 border-rose-500/25',
  info: 'bg-indigo-500/10 text-indigo-300 border-indigo-500/30',
}

export function Selo({ tom = 'neutro', icone: Icone, children, className = '' }) {
  return (
    <span className={`inline-flex items-center gap-1.5 border rounded-full ` +
                     `px-2 py-0.5 text-xs font-medium ${TONS[tom]} ${className}`}>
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
    <div className={`bg-zinc-900 border border-zinc-800 rounded-xl overflow-hidden ${className}`}>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs text-zinc-300">{children}</table>
      </div>
    </div>
  )
}

export const CABECALHO_TABELA = 'bg-zinc-950/60 text-zinc-400 border-b border-zinc-800'
export const TH = 'p-3 font-medium whitespace-nowrap'
export const TD = 'p-3 align-top'
export const CORPO_TABELA = 'divide-y divide-zinc-800/50'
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

export function Vazio({ children }) {
  return <div className="text-center text-sm text-zinc-500 py-10">{children}</div>
}
