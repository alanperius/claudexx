# ![Claudexx — Troque de agente. Mantenha o contexto.](docs/assets/github-banner.png)

**Alterne entre o Claude Code e o OpenAI Codex sem explicar a tarefa duas vezes.** O Claudexx vincula as duas conversas que você escolher. Envie o contexto selecionado nos dois sentidos e continue nas mesmas abas.

[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE) · [Instalação](#instalação) · [Primeira transferência](#primeira-transferência) · [English](README.md)

![Demonstração ilustrativa em duas abas vinculadas. A conversa no Claude Code começa com PostgreSQL. O Codex recupera a escolha e acrescenta Prisma. Na aba original do Claude, o usuário executa /to-claude, aguarda o aviso e pergunta o que mudou. O Claude responde com o plano atualizado.](docs/assets/claudexx-demo.gif)

*Demonstração ilustrativa com abas vinculadas.* [Vídeo vertical (20 s)](docs/assets/claudexx-vertical.mp4) · [Vídeo horizontal (17,2 s)](docs/assets/claudexx-demo.mp4)

## Quando usar

- **Várias sessões na mesma pasta?** Inicie a transferência na aba desejada. O Claudexx identifica a conversa pelo ID da sessão.
- **Precisa trocar de agente no meio da tarefa?** Leve a decisão e o próximo passo. Na volta, envie as novidades à conversa original.
- **A conversa ficou longa?** O Claudexx seleciona trechos que cabem no limite de contexto. Você pode buscar detalhes anteriores no histórico local filtrado.

Você escolhe quando transferir. Cada nova transferência acrescenta as mudanças elegíveis à mesma sessão vinculada.

## Instalação

O ambiente testado é macOS em Apple Silicon, Python 3.10+, Claude Code 2.1.347 com Mods habilitado e Codex CLI 0.177.4. O plugin Claude declara versão mínima 2.1.346. Instale os dois plugins pelo [canal oficial `main`](docs/install.md#install-the-plugins). Enquanto o repositório for privado, você precisa de acesso a ele.

## Primeira transferência

1. Na conversa do Claude que deseja transferir, envie uma primeira mensagem e aguarde o fim do turno. Execute `/to-codex --claude-alias claude` se `claude` abrir o mesmo perfil isolado. Se você já usa um alias para esse perfil, informe o nome dele.
2. Execute o `codex resume <CODEX_UUID>` exibido em outra aba. Se o Codex perguntar, escolha **Use session directory**.
3. Depois do turno no Codex, envie `$claudexx:to-claude` sozinho. Isso prepara a atualização para a conversa vinculada.

### Se as abas estiverem abertas

Volte à aba original do Claude, execute `/to-claude` e envie a próxima mensagem. Para mandar novas mudanças ao Codex, use `/to-codex` e volte à aba vinculada se ela ainda estiver conectada ao mesmo servidor local. A próxima resposta do Codex pode usar as novidades. As mensagens antigas na tela podem continuar iguais.

### Se uma aba estiver fechada

Para o Codex, use `codex resume <CODEX_UUID>`. Para o Claude, execute o `<alias-claude> --resume <CLAUDE_UUID>` exibido no mesmo perfil com o plugin habilitado e envie a próxima mensagem. Os plugins copiam o comando de retomada quando o clipboard está disponível.

## Comandos e contexto

| Comando | O que faz |
| --- | --- |
| `/to-codex` | Prepara a transferência com o maior orçamento de contexto disponível. |
| `/claudexx:to-codex` | Usa o comando com namespace se o nome curto estiver ocupado. |
| `$claudexx:to-claude` | Prepara o retorno na aba vinculada do Codex. O autocomplete pode expandir `$to-claude`. |
| `/to-claude` | Prepara a atualização para a próxima mensagem da conversa original. |
| `codexp sessions` / `codexp status` | Consulta vínculos e trabalho pendente com o launcher independente ou o do pacote. |

Passe `--deep`, `--standard` ou `--light` no `/to-codex` para reduzir a seleção. `--claude-alias` e `--codex-alias` registram comandos existentes para cada vínculo. Use `--no-copy` para preservar o clipboard. O [guia de comandos](docs/commands.md) explica aliases, recuperação e consultas locais.

## Privacidade e armazenamento

O arquivo local preserva histórico elegível e filtrado. Trechos escolhidos, metadados de arquivos e Git e resultados de consultas posteriores podem chegar ao provedor do modelo. O arquivo pode continuar disponível após apagar o JSONL original ou desinstalar o plugin.

Use `codexp storage --details` para consultar o espaço ocupado e [a prévia de remoção](docs/commands.md#local-storage-and-retention) para examinar arquivos órfãos elegíveis. [Privacidade e retenção](docs/privacy.md)

## Compatibilidade e suporte

A troca entre abas usa sessões locais vinculadas. Aguarde o turno atual e resolva avisos de permissão quando necessário. No Codex 0.177.4, **Hook stopped** é o cabeçalho do host para o atalho local de retorno. O resultado do Claudexx aparece logo abaixo. Veja [o escopo da validação](docs/development-validation.md) e o [guia de solução de problemas](docs/troubleshooting.md).

[Roadmap](ROADMAP.md) · [Histórico de mudanças](CHANGELOG.md) · [Contribuição](CONTRIBUTING.md) · [Segurança](SECURITY.md) · [Licença MIT](LICENSE)

O Claudexx é um projeto independente. A Anthropic e a OpenAI não mantêm, patrocinam ou endossam o projeto. Os nomes dos dois agentes indicam compatibilidade.
