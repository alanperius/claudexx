# ![Claudexx — Troque de agente. Mantenha o contexto.](docs/assets/github-banner.png)

**Alterne entre o Claude Code e o OpenAI Codex sem explicar a tarefa duas vezes.** O Claudexx vincula as duas conversas que você escolher. Envie o contexto selecionado nos dois sentidos e continue nas mesmas abas.

[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE) · [Instalação](#instalação) · [Primeira transferência](#primeira-transferência) · [English](README.md)

![Com as duas abas abertas, o usuário envia o plano do Claude ao Codex, acrescenta Prisma e espera o turno terminar. Na aba original do Claude, executa /to-claude e pergunta o que mudou. O Claude mantém PostgreSQL e recomenda Prisma para acesso aos dados.](docs/assets/claudexx-demo.gif)

*Abas abertas · demonstração ilustrativa.* [Vídeo vertical (23 s)](docs/assets/claudexx-vertical.mp4) · [Vídeo horizontal (20 s)](docs/assets/claudexx-demo.mp4)

[Codex → Claude Code → Codex (GIF, 25 s)](docs/assets/claudexx-demo-codex-to-claude.gif) · Como retomar uma conversa já vinculada quando a aba do Claude está fechada.

## Quando usar

- **Várias sessões na mesma pasta?** Inicie a transferência na aba desejada. O Claudexx identifica a conversa pelo ID da sessão.
- **Precisa trocar de agente no meio da tarefa?** Leve a decisão e o próximo passo. Na volta, envie as novidades à conversa original.
- **A conversa ficou longa?** O Claudexx seleciona trechos que cabem no limite de contexto. Você pode buscar detalhes anteriores no histórico local filtrado.

Você escolhe quando transferir. Cada nova transferência acrescenta as mudanças elegíveis à mesma sessão vinculada.

## Instalação

O ambiente testado é macOS em Apple Silicon, Python 3.10+, Claude Code 2.1.347 com Mods habilitado e Codex CLI 0.177.4. O plugin Claude declara versão mínima 2.1.346. Instale os dois plugins pelo [canal oficial `main`](docs/install.md#install-the-plugins).

## Primeira transferência

Com os dois plugins na **0.3.0-beta.4**, o primeiro vínculo começa no Claude Code.

1. Na conversa original do Claude, aguarde o fim do turno e execute `/to-codex`. Para salvar o comando de retomada, use `/to-codex --claude-alias claude` se `claude` abrir esse mesmo perfil. Caso contrário, substitua `claude` pelo alias do perfil.
2. Em outra aba do terminal, cole o comando `codex resume <CODEX_UUID>` exibido. Se o Codex perguntar, escolha **Use session directory**.
3. No Codex, peça para acrescentar Prisma ao plano e aguarde o fim do turno. Escolha como voltar ao Claude.

| Cenário | Codex | Claude |
| --- | --- | --- |
| Ambas as abas abertas, **Push** | `$claudexx:to-claude` | Volte à aba original e continue a conversa. |
| Ambas as abas abertas, **Pull** | Nenhum comando | Execute `/to-claude` na aba original e envie a próxima mensagem. |
| Claude fechado | `$claudexx:to-claude` | Execute o comando exibido ou abra a conversa vinculada pelo seletor. Depois, envie a próxima mensagem. |

### Se as abas estiverem abertas

[Veja o Push a partir do Codex (GIF de 16 segundos)](docs/assets/claudexx-demo-push.gif). Quando o Codex mostrar **Ready for your next message**, faça sua pergunta diretamente na aba vinculada do Claude. Pode pular o `/to-claude`.

Por padrão, o Claudexx oferece cada nova prévia de retorno uma vez. As respostas seguem o formato que você pediu, e as atualizações sem confirmação ficam no arquivo privado. Para reapresentar esse contexto, execute `/to-claude --retry` na aba vinculada. Veja [como recuperar um retorno](docs/troubleshooting.md#recover-an-unconfirmed-claude-update).

Para enviar novas decisões ao Codex, execute `/to-codex` no Claude e volte à mesma aba do Codex se ela continuar conectada ao mesmo servidor local. Envie a próxima pergunta ali. As mensagens antigas na tela podem continuar iguais.

### Se uma aba estiver fechada

- **Claude fechado.** Na sessão já vinculada do Codex, aguarde o fim do turno e envie `$claudexx:to-claude` sozinho para preparar o retorno. Em outra aba do terminal, execute o comando exibido, por exemplo, `claude --resume <CLAUDE_UUID>`, com o perfil vinculado e o plugin ativo. Se não houver alias salvo, abra a conversa vinculada pelo seletor do Claude Code. A retomada já prepara a atualização para sua próxima mensagem.
- **Codex fechado.** Execute o comando `codex resume <CODEX_UUID>` exibido pelo `/to-codex`.

Os plugins copiam o comando de retomada quando a área de transferência está disponível.

## Comandos e contexto

| Comando | O que faz |
| --- | --- |
| `/to-codex` | Prepara a transferência com o maior orçamento de contexto disponível. |
| `/claudexx:to-codex` | Usa o comando com namespace se o nome curto estiver ocupado. |
| `$claudexx:to-claude` | Prepara a próxima mensagem do Claude a partir do Codex e exibe o comando de retomada se houver alias. O autocomplete pode expandir `$to-claude`. |
| `/to-claude` | Busca as novidades do Codex para a próxima mensagem na aba original do Claude. |
| `codexp sessions` / `codexp status` | Consulta vínculos e trabalho pendente com o launcher independente ou o do pacote. |

Passe `--deep`, `--standard` ou `--light` no `/to-codex` para reduzir a seleção. `--claude-alias` e `--codex-alias` registram comandos existentes para cada vínculo. Use `--no-copy` para preservar o clipboard. O [guia de comandos](docs/commands.md) explica aliases, recuperação e consultas locais.

## Privacidade e armazenamento

O arquivo local preserva histórico elegível e filtrado. Trechos escolhidos, metadados de arquivos e Git e resultados de consultas posteriores podem chegar ao provedor do modelo. O arquivo pode continuar disponível após apagar o JSONL original ou desinstalar o plugin.

Use `codexp storage --details` para consultar o espaço ocupado e [a prévia de remoção](docs/commands.md#local-storage-and-retention) para examinar arquivos órfãos elegíveis. [Privacidade e retenção](docs/privacy.md)

## Compatibilidade e suporte

A troca entre abas usa sessões locais vinculadas. Aguarde o turno atual e resolva avisos de permissão quando necessário. No Codex 0.177.4, **Hook stopped** é o cabeçalho do host para o atalho local de retorno. O resultado do Claudexx aparece logo abaixo. Veja [o escopo da validação](docs/development-validation.md) e o [guia de solução de problemas](docs/troubleshooting.md).

[Roadmap](ROADMAP.md) · [Histórico de mudanças](CHANGELOG.md) · [Contribuição](CONTRIBUTING.md) · [Segurança](SECURITY.md) · [Licença MIT](LICENSE)

O Claudexx é um projeto independente. A Anthropic e a OpenAI não mantêm, patrocinam ou endossam o projeto. Os nomes dos dois agentes indicam compatibilidade.
