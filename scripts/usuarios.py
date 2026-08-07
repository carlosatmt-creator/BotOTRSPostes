"""Gerência de usuários pela linha de comando.

    python scripts/usuarios.py listar
    python scripts/usuarios.py criar carlos --admin
    python scripts/usuarios.py senha carlos
    python scripts/usuarios.py excluir joao

Existe por dois motivos, e o primeiro é de segurança:

- **O primeiro administrador nasce aqui, não pela web.** Uma tela que oferece
  "criar admin" enquanto não há nenhum usuário é uma janela de tomada de conta:
  quem chegar primeiro no endereço vira dono do sistema. Como a aplicação está
  publicada na internet, essa janela seria explorável de fora.
- **É o caminho de volta.** Se alguém esquecer a senha, ou o último admin for
  perdido, este script roda dentro do container e destrava — sem ele, a única
  saída seria editar o banco à mão.

A senha é pedida interativamente (`getpass`), nunca por argumento: argumento
fica no histórico do shell e aparece no `ps` para qualquer usuário da máquina.
"""
import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import usuarios as u  # noqa: E402


def _pedir_senha():
    senha = getpass.getpass("Senha: ")
    if senha != getpass.getpass("Repita a senha: "):
        raise SystemExit("As senhas não conferem; nada foi alterado.")
    return senha


def cmd_listar(_args):
    lista = u.listar_usuarios()
    if not lista:
        print("Nenhum usuário cadastrado. Crie o primeiro administrador com:")
        print("    python scripts/usuarios.py criar <nome> --admin")
        return
    print(f"{'id':>3}  {'usuário':<20} {'papel':<10} {'ativo':<6} último acesso")
    for x in lista:
        print(f"{x['id']:>3}  {x['usuario']:<20} {x['papel']:<10} "
              f"{'sim' if x['ativo'] else 'não':<6} {x['ultimo_acesso'] or '—'}")


def cmd_criar(args):
    papel = u.PAPEL_ADMIN if args.admin else u.PAPEL_OPERADOR
    try:
        ident = u.criar_usuario(args.usuario, _pedir_senha(), papel)
    except ValueError as e:
        raise SystemExit(f"ERRO: {e}")
    print(f"Usuário '{args.usuario}' criado como {papel} (id {ident}).")


def cmd_senha(args):
    alvo = next((x for x in u.listar_usuarios()
                 if x["usuario"].lower() == args.usuario.lower()), None)
    if not alvo:
        raise SystemExit(f"ERRO: usuário '{args.usuario}' não existe.")
    try:
        u.trocar_senha(alvo["id"], _pedir_senha())
    except ValueError as e:
        raise SystemExit(f"ERRO: {e}")
    print(f"Senha de '{alvo['usuario']}' trocada. As sessões dele foram encerradas.")


def cmd_excluir(args):
    alvo = next((x for x in u.listar_usuarios()
                 if x["usuario"].lower() == args.usuario.lower()), None)
    if not alvo:
        raise SystemExit(f"ERRO: usuário '{args.usuario}' não existe.")
    try:
        u.excluir_usuario(alvo["id"])
    except ValueError as e:
        raise SystemExit(f"ERRO: {e}")
    print(f"Usuário '{alvo['usuario']}' excluído; as sessões dele foram derrubadas.")


def main():
    p = argparse.ArgumentParser(description="Usuários do BotOTRSPostes.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("listar", help="mostra todos os usuários").set_defaults(f=cmd_listar)

    criar = sub.add_parser("criar", help="cria um usuário (a senha é pedida na hora)")
    criar.add_argument("usuario")
    criar.add_argument("--admin", action="store_true",
                       help="cria como administrador (sem isto, usuário normal)")
    criar.set_defaults(f=cmd_criar)

    senha = sub.add_parser("senha", help="troca a senha e encerra as sessões")
    senha.add_argument("usuario")
    senha.set_defaults(f=cmd_senha)

    excluir = sub.add_parser("excluir", help="exclui o usuário e derruba as sessões")
    excluir.add_argument("usuario")
    excluir.set_defaults(f=cmd_excluir)

    args = p.parse_args()
    args.f(args)


if __name__ == "__main__":
    main()
