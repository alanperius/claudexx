# Claudexx

Continue no Codex uma conversa do Claude Code e leve o progresso de volta à conversa original. O Claudexx guarda um histórico local filtrado para que você possa trocar de agente sem começar de novo.

O Claudexx é independente, sem afiliação, patrocínio ou manutenção pela Anthropic ou pela OpenAI. Os nomes dos dois agentes indicam compatibilidade.

[English](README.md) · [Privacidade](docs/privacy.md) · [Comandos](docs/commands.md)

## Requisitos

- macOS, Python 3.10+ e os dois CLIs nativos. A validação nativa usou Apple Silicon e Codex CLI 0.177.4.
- Claude Code com Mods habilitado. O comando de ida foi exercitado no Claude Code 2.1.346. Use um perfil isolado que já exista.
- Acesso ao marketplace selecionado. O hook do Codex usa a aprovação nativa do CLI.

## Primeira transferência

1. Abra seu perfil isolado do Claude. Instale o plugin seguindo o [guia do marketplace](docs/marketplace.md).
2. Na conversa que deseja transferir, execute `/to-codex --claude-alias claude-work`. Substitua o exemplo pelo alias que você já usa. Cole `codex resume <CODEX_UUID>` em outra aba. Se aparecer a escolha de diretório, use **Use session directory** para manter o projeto da conversa.
3. Com o [plugin complementar](docs/codex-plugin.md), use `$to-claude` depois do turno do Codex. Se a aba original do Claude estiver aberta, volte a ela, rode `/to-claude` e envie a próxima mensagem. Se estiver fechada, execute o comando de retomada exibido e envie a próxima mensagem.

Quando transferir do Claude novamente, volte à aba vinculada do Codex se ela estiver aberta no mesmo servidor local. Caso contrário, use o comando de retomada. As novidades ficam disponíveis no próximo turno do Codex. As mensagens antigas exibidas na tela podem continuar iguais.

Os aliases ficam associados ao vínculo. É possível escolher outro com `--claude-alias` ou `--codex-alias`. Nas próximas trocas, o Claudexx mantém os IDs e adiciona as novidades elegíveis. O [guia de comandos](docs/commands.md) cobre o seletor e a consulta de histórico.

## Privacidade e armazenamento

O arquivo local preserva mais conteúdo elegível que o contexto inicial enviado à sessão. Trechos escolhidos, metadados de Git e resultados de consultas posteriores podem chegar ao provedor do modelo. O arquivo filtrado pode continuar disponível após apagar o JSONL original ou desinstalar o plugin.

Confira o [ciclo de vida dos dados](docs/privacy.md) e a [prévia de remoção](docs/commands.md#local-storage-and-retention). O [guia de instalação](docs/install.md) explica a instalação alternativa pelo terminal, atualização, reversão e desinstalação.

O [relatório de validação](docs/development-validation.md) distingue CLI nativo, provedores simulados e testes pendentes. Veja também [contribuição](CONTRIBUTING.md), [segurança](SECURITY.md) e [licença MIT](LICENSE).
