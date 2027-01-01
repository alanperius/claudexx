# ![Claudexx — Troque de agente. Mantenha o contexto.](docs/assets/github-banner.png)

**Já usa o Claude Code e o Codex?** Mantenha seus terminais, suas sessões e seu fluxo de trabalho. O Claudexx conecta os dois.

Quando atingir o limite de uso de um agente ou quiser trocar de modelo, continue no outro com trechos do histórico da mesma tarefa. Para voltar, use a aba original.

[Versões publicadas](https://github.com/alanperius/claudexx/releases) · [![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE) · [Instalação](#instalação) · [Primeira transferência](#primeira-transferência) · [English](README.md)

![Com as duas abas abertas, o usuário envia o plano do Claude ao Codex, acrescenta Prisma e espera o turno terminar. Na aba original do Claude, executa /to-claude e pergunta o que mudou. O Claude mantém PostgreSQL e recomenda Prisma para acesso aos dados.](docs/assets/claudexx-demo.gif)

*Abas abertas · demonstração ilustrativa.* [Vídeo vertical (23 s)](docs/assets/claudexx-vertical.mp4) · [Vídeo horizontal (20 s)](docs/assets/claudexx-demo.mp4)

## Instalação

Tenha Git e uma versão do Python que ainda receba atualizações. O bridge requer Python 3.10 ou posterior. Os testes multiplataforma mais recentes usam Claude Code 2.1.347 com Mods habilitado e Codex CLI 0.178.0. Consulte a [matriz de validação por plataforma](docs/platform-support.md). O plugin do Claude requer a versão 2.1.346 ou mais recente.

No Windows nativo, siga a [configuração no PowerShell](docs/install.md#native-windows-and-wsl2) e a [instalação pelo catálogo local](docs/install.md#native-windows-powershell-installation).

No macOS, Linux e WSL2, use um terminal configurado para seu perfil separado do Claude Code. Para criar um perfil, execute `export CLAUDE_CONFIG_DIR="$HOME/.claude-claudexx"` e entre na sua conta quando o Claude Code solicitar. Se já usar um alias para o perfil, substitua `claude` pelo alias.

```sh
claude plugin install claudexx --marketplace 'https://github.com/alanperius/claudexx.git#main'
codex plugin marketplace add https://github.com/alanperius/claudexx.git --ref main
codex plugin add claudexx@claudexx-local
```

Os marketplaces públicos funcionam por HTTPS sem conta no GitHub nem chave SSH. Use as contas do Claude Code e do Codex normalmente para enviar mensagens aos modelos. O Claudexx dispensa conta e assinatura próprias. [Instalação, atualização e rollback](docs/install.md)

## Primeira transferência

**No Mac com Apple Silicon, basta usar duas abas.** Abra o Claude Code com seu perfil separado na primeira aba. Deixe a segunda no prompt do terminal. O comando gerado pelo Claude já abre o Codex. Use a mesma conta e o mesmo diretório do Codex nas duas abas. [Guia do Mac e recuperação](docs/install.md#two-tabs-on-apple-silicon) · [Alternativa no Windows](docs/troubleshooting.md#windows-native-codex-cannot-attach-to-its-local-daemon)

Na aba do Claude, use o mesmo alias ou defina o mesmo `CLAUDE_CONFIG_DIR` antes de abrir o `claude`. Envie uma mensagem como “Vamos usar SQLite no projeto Bordo. Falta escolher onde guardar o arquivo. Aguarde minha decisão”. Aguarde o fim do turno.

1. Nessa conversa do Claude, execute `/to-codex`. Para salvar o comando de retomada, use `/to-codex --claude-alias claude` se `claude` abrir esse mesmo perfil. Caso contrário, substitua `claude` pelo alias do perfil.
2. Confira se apareceu `Clipboard: Copied`. Se aparecer outro aviso, copie primeiro o comando exibido pelo Claude. Cole a linha no prompt do terminal da segunda aba e pressione Enter. O comando padrão é `codex resume <CODEX_UUID>`, já com o UUID preenchido. Se o Codex perguntar, escolha **Use session directory**. Antes de usar Push, abra `/hooks` e revise o hook do Claudexx na tela de confiança do Codex.
3. No Codex, experimente digitar `continue`. Neste exemplo, confira se o Codex reconhece que falta decidir onde guardar o arquivo. Uma aprovação no histórico não concede nova permissão. Se faltar algum detalhe, [confira o vínculo e os trechos](docs/troubleshooting.md#codex-misses-a-detail-from-claude). Aguarde o fim do turno antes de voltar ao Claude.

| Cenário | Codex | Claude |
| --- | --- | --- |
| Ambas as abas abertas, **Push** | `$claudexx:to-claude` | Volte à aba original e continue a conversa. |
| Ambas as abas abertas, **Pull** | Nenhum comando | Execute `/to-claude` na aba original e envie a próxima mensagem. |
| Claude fechado | `$claudexx:to-claude` | Execute o comando exibido ou abra a conversa vinculada pelo seletor. Depois, envie a próxima mensagem. |

### Se as abas estiverem abertas

[Veja o Push a partir do Codex (GIF de 16 segundos)](docs/assets/claudexx-demo-push.gif). Quando o Codex mostrar **Ready for your next message**, faça sua pergunta diretamente na aba vinculada do Claude. Push e Pull usam um comando de transferência cada. No Push, vá direto à próxima mensagem no Claude.

Por padrão, o Claudexx oferece cada nova prévia de retorno uma vez. As respostas seguem o formato que você pediu, e as atualizações sem confirmação ficam no arquivo privado. Para reapresentar esse contexto, execute `/to-claude --retry` na aba vinculada. Veja [como recuperar um retorno](docs/troubleshooting.md#recover-an-unconfirmed-claude-update).

Para enviar novas decisões ao Codex, execute `/to-codex` no Claude e volte à mesma aba do Codex se ela continuar conectada ao mesmo servidor local. Envie a próxima pergunta ali. As mensagens antigas na tela podem continuar iguais.

### Se uma aba estiver fechada

- **Claude fechado.** Na sessão já vinculada do Codex, aguarde o fim do turno e envie `$claudexx:to-claude` sozinho para preparar o retorno. Em outra aba do terminal, execute o comando exibido, por exemplo, `claude --resume <CLAUDE_UUID>`, com o perfil vinculado e o plugin ativo. Se não houver alias salvo, abra a conversa vinculada pelo seletor do Claude Code. A retomada já prepara a atualização para sua próxima mensagem.
- **Codex fechado.** Execute `/to-codex` na conversa original do Claude para obter de novo o comando com o mesmo UUID. Se aparecer **Previous session available**, você pode reabrir a sessão verificada, mas as últimas alterações do Claude **não foram enviadas**. [Entenda o aviso](docs/troubleshooting.md#previous-session-available).

Os plugins copiam o comando de retomada quando a área de transferência está disponível. O [GIF de retomada (25 s)](docs/assets/claudexx-demo-codex-to-claude.gif) mostra um perfil que já tem `claude` salvo como comando de retomada.

## O que passa de um agente para o outro

- **Sessões vinculadas.** A conversa escolhida é usada mesmo quando várias sessões compartilham a mesma pasta.
- **Transferência incremental.** Acrescente novas decisões e mudanças elegíveis ao vínculo existente.
- **Histórico seletivo.** Transfira trechos dentro do limite do destino e consulte detalhes anteriores no arquivo filtrado local.

### Novidades da 1.1.0

Confira a transferência com `/to-codex --preview`. Para conferir a volta, use `/to-claude --preview` no Claude ou `$to-claude --preview` no Codex. Para diagnosticar problemas de instalação, execute `/to-codex --doctor` no Claude.

O Claudexx destaca decisões, restrições, possíveis edições sobrepostas e resultados de testes registrados. Um título próximo é uma pista. Os modelos ainda podem confundir projetos semelhantes ou deixar passar uma mudança de regra. Confira os registros originais antes de agir. Planos e aprovações anteriores não dão permissão para agir agora.

Atualizou da 1.1.3? Execute `/to-codex` na conversa original. Se o vínculo for confirmado, trechos que faltavam podem chegar à mesma sessão do Codex. Confira as aprovações pendentes antes de agir.

[Como atualizar a partir das versões 1.0.1 a 1.1.3](docs/install.md#update-from-101) · [Continuidade e retorno à versão anterior](docs/continuity.md) · [Resultados e limites](docs/reliability.md#resumo-em-português)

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

Os comandos preparam o contexto localmente. A próxima mensagem pode incluir esse contexto e contar no uso normal de tokens do agente. Use `codexp storage --details` para consultar o espaço ocupado e [a prévia de remoção](docs/commands.md#local-storage-and-retention) para examinar arquivos órfãos elegíveis. [Privacidade e retenção](docs/privacy.md)

## Compatibilidade e suporte

A troca entre abas usa sessões locais vinculadas. Aguarde o turno atual e resolva avisos de permissão quando necessário. No Codex 0.177.4, **Hook stopped** é o cabeçalho do host para o atalho local de retorno. O resultado do Claudexx aparece logo abaixo. Veja [o escopo da validação](docs/development-validation.md) e o [guia de solução de problemas](docs/troubleshooting.md).

[Relatar um problema ou sugerir uma melhoria](https://github.com/alanperius/claudexx/issues/new/choose) · [Roadmap](ROADMAP.md) · [Histórico de mudanças](CHANGELOG.md) · [Contribuição](CONTRIBUTING.md) · [Segurança](SECURITY.md) · [Licença MIT](LICENSE)

O Claudexx é um projeto independente. A Anthropic e a OpenAI não mantêm, patrocinam ou endossam o projeto. Os nomes dos dois agentes indicam compatibilidade.
