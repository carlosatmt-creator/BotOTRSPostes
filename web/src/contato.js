// Contato do desenvolvedor, mostrado no aviso de pausa (v1.66.0).
//
// Número e texto pedidos pelo dono do sistema em 16/11/2026. O link é o
// `wa.me` oficial: abre a conversa no WhatsApp (app ou web) com a mensagem
// já escrita, sem passar por servidor nosso. O texto vai codificado — sem
// isso o "?" e os acentos quebravam a mensagem no meio.
export const TELEFONE_CARLOS = '5534999162531'     // +55 (34) 99916-2531
export const MENSAGEM_INTERESSE =
  'Olá, tenho interesse no desenvolvimento de um novo sistema de automação.'
export const LINK_WHATSAPP_CARLOS =
  `https://wa.me/${TELEFONE_CARLOS}?text=${encodeURIComponent(MENSAGEM_INTERESSE)}`
