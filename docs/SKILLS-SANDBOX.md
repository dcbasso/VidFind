# Sandbox de scripts de skills

Skills de mercado (`SKILL.md` + pasta `scripts/`) podem trazer código. Rodar código de terceiros no
mesmo processo do `web` seria entregar o servidor, então os scripts só rodam no container
**`skill-runner`**, separado e preso.

## O que roda e o que não roda
- Só scripts `.py` (`python3 -I -B`) e `.sh` (`sh`), vindos do `.zip` importado. Outros tipos (`.js`, `.rb`…) são
  listados na tela de revisão e **nunca executados**.
- Só a biblioteca padrão: sem internet, sem `pip`. Script que baixa algo ou chama API falha, e o modelo é instruído a
  fazer o trabalho sozinho a partir da transcrição.
- O script vê **apenas** a pasta de trabalho do pedido: os arquivos da skill, `transcript.txt` (transcrição do vídeo
  escolhido) e `instruction.txt`. O acervo, as legendas e o banco **não existem** dentro do runner.
- O modelo só escolhe *qual* script da skill rodar e com quais argumentos (lista de textos, sem shell). Não há
  ferramenta para escrever código novo.

## Camadas de isolamento
| Camada | Como |
|---|---|
| Rede | `network_mode: none` (só existe `lo`) |
| Sistema de arquivos | `read_only: true`; pasta de trabalho numa `tmpfs` de 64 MB, apagada a cada execução |
| Dados | acervo, legendas e SQLite **não montados**; comunicação só pelo volume `skill_spool` (caixa de correio) |
| Identidade | o script roda como uid/gid 65534, sem grupos; `no-new-privileges` |
| Capabilities | `cap_drop: ALL` + só as do *supervisor* (`SETUID SETGID CHOWN KILL DAC_OVERRIDE FOWNER`); o script as perde ao largar o uid |
| Recursos | container: 512 MB, 1 CPU, 64 pids. Script: CPU = timeout, memória 384 MB, 16 processos, arquivo 8 MB, 64 descritores |
| Tempo | 20 s por script (máx. 60), morto por grupo de processos |
| Resíduos | ao fim, mata todo processo do uid do script (inclusive quem fez `setsid`) |
| Ambiente | variáveis de ambiente mínimas (nada herdado: sem chaves) |
| Saída | stdout/stderr truncados em 20 KB; até 5 arquivos de resultado de 20 KB |

## Fluxo de confiança
1. Admin importa o `.zip`. Fica **pendente**; o conteúdo dos scripts é guardado (≤ 64 KB cada, ≤ 256 KB no total).
2. Na revisão o admin **lê o código** e vê se o sandbox está ativo.
3. Ativar exige confirmar a leitura (`confirm_scripts`) e o `skill-runner` precisa estar vivo (heartbeat); senão 409.
4. Na execução, se o `skill-runner` caiu, a skill não roda (503) em vez de cair para outro modo.
5. Se as instruções da skill citam um script e o modelo responde sem rodá-lo, o servidor o obriga a rodar uma vez antes de
   aceitar a resposta (modelos pequenos inventam o resultado do script; medido com `qwen2.5:7b`).

## Testar o isolamento (na VM de testes)
```bash
python3 scripts/test-sandbox.py
```
Sobe o runner com as mesmas flags do compose e executa 17 ataques: rede (IP e DNS), voltar a root, ler o spool e
`/proc/1`, escrever fora da pasta, estourar memória, fork bomb, laço infinito, daemon com `setsid`, arquivo gigante,
stdout gigante, vazamento de ambiente e acesso a acervo/banco. Erro do próprio supervisor conta como falha.

## Limites conhecidos
- O isolamento é de container (namespaces + cgroups + capabilities), não de VM. Um bug do kernel/runtime pode furá-lo;
  use o runner num host que você aceite arriscar, ou rode o Docker em modo rootless/gVisor se o risco importar.
- O `web` precisa rodar como root (ou mesmo uid do runner) para gravar no `skill_spool` (modo `0700`).
- Sem GPU, sem pacotes extras. Skills que dependem de bibliotecas não funcionam aqui.
- Os scripts não veem o vídeo, só a transcrição.
