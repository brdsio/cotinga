# Segurança

## Relatar uma falha

Não abra uma issue pública. Na aba Security do repositório no GitHub, use
"Report a vulnerability", que cria um aviso privado. Diga o que é afetado,
como reproduzir e qual versão ou commit você usou. Monte o exemplo com dados
inventados: nunca envie notas, extratos ou o banco de alguém.

## O que o Cotinga protege

- **Dados em disco**: o banco é criptografado com SQLCipher, e a chave fica
  fora da pasta do projeto ([a chave](docs/operacao.md#a-chave-do-banco)).
- **Senhas**: guardadas com Argon2id.
- **Sessão**: token aleatório num cookie `HttpOnly` e `SameSite=Lax`, com só
  o hash no banco; dura 30 dias. Trocar a senha encerra as outras sessões.
- **Gravações**: exigem a origem permitida e um token CSRF que confere com o
  da sessão.
- **Login**: limitado a dez falhas por e-mail e trinta por endereço em 15
  minutos.
- **Entre contas**: toda consulta filtra pela pessoa da sessão.
- **Rede**: o app só escuta na própria máquina. Dele saem pedidos a fontes
  públicas de dados e, se ligado, ao GitHub.

## Escopo

São falhas: ler o banco sem a chave; a chave sair do cofre sem pedido; uma
conta ver ou alterar dados de outra; contornar sessão, CSRF ou o limite de
login; um arquivo de fonte pública executar código ou gravar fora do cache;
o [servidor MCP](docs/mcp.md) gravar sem `confirm_changes`.

Não são: o que faz alguém que já controla a sua conta no sistema
operacional, porque tem acesso à mesma chave; e o que o provedor do modelo
faz com o que você consulta pelo MCP.
