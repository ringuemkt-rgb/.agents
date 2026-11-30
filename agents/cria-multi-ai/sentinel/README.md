# CRIA Sentinel 0.2 — proposta de módulo complementar

Monitor determinístico do CRIA Multi-AI para Python 3.11+. Sem dependências externas. Não modifica o repositório, não instala modelos, não usa HF_TOKEN, não chama inferência, não inicia Jobs e não agenda nada. O código usa exclusivamente GET HTTPS para GitHub e metadados públicos do Hugging Face. Não segue redirecionamentos. O token GitHub, se autorizado explicitamente, nunca é enviado ao Hugging Face.

## Executar localmente (Python 3.11+)

```sh
python -m unittest discover -s tests -v
python sentinel.py
python sentinel.py --json > audit.json
python sentinel.py --baseline audit.json --json > audit-next.json
```

O JSON é emitido no stdout; o redirecionamento é uma escolha do operador. Conserve relatórios fora do Git se contiverem identificadores privados. A primeira consulta de cada modelo estabelece a linha de base e é reportada como parcial. Não sobrescreva uma linha de base antes de revisar mudanças. Código de saída: 0 normal, 1 alerta, 2 parcial. Alertas e pendências coexistem no relatório.

Se o GitHub exigir autenticação, utilize apenas um token próprio, com permissões de leitura mínimas, no ambiente privado `GH_TOKEN`, e acrescente `--github-auth`. Não copie tokens dos conectores do ChatGPT. Não conceda novas permissões sem aprovação. O token não é necessário para endpoints públicos acessíveis anonimamente. Se alertas privados não estiverem acessíveis, o sistema não os declara saudáveis.

## Plugin privado

O script não possui sessão do Plugin Creator. Exporte a release privada por uma interface autorizada e extraia-a em uma pasta local. Passe `--plugin-dir /caminho/export`. A ferramenta compara manifesto, inventário e termos do contrato. A checagem é textual, não uma prova de equivalência semântica. Por padrão a atualidade do export fica parcial. Somente se o operador tiver confirmado naquele dia que o export corresponde à release ativa, pode acrescentar `--plugin-release-verified`; é uma declaração humana, não verificação independente do script. Não coloque export, credenciais ou conteúdo privado no repositório.

## Agendamento (proposta, não instalado)

A vigília já existente no ChatGPT não foi modificada. Se houver uma máquina própria sempre ligada, pode-se aprovar uma rotina diária local chamando o script às 12:00 UTC (09:00 BRT) e mantendo os relatórios. Não execute via GitHub Actions adicional sem conferir a cota e autorizar. Tolerância do cron de CI: 120 minutos por padrão, ajustável via `--grace-minutes`. A hora de início é aproximada à data UTC observada; atrasos que cruzam a meia-noite podem ser ambíguos. Uma execução em atraso não é falha dos testes. Não há reexecução automática.

## Limites e integração

- Histórico: endpoint específico, endpoint geral paginado, fallback geral sem parâmetros. Filtra branch main, evento schedule, nome e caminho. Verifica os cinco runs recentes disponíveis e os jobs/steps do último. Não recupera conteúdo integral de logs, nem comprova a completude de todo o histórico.
- Configuração: checagem textual do YAML; não é parser nem auditor de todos os caminhos de execução. Dependências diretas fixadas são consultadas na base de avisos do GitHub. Transitivas, supply chain e falhas desconhecidas exigem auditoria adicional. Alertas privados são consultados se houver autorização existente.
- Modelos: consulta de revisão e triagem de títulos da página de discussões disponível. Mudanças de SHA e títulos de risco geram revisão, não conclusão automática de vulnerabilidade. Não verifica pesos, não faz download e não testa inferência. Não cobre todas as discussões históricas nem todos os CVEs de bibliotecas usadas pelos modelos.
- Plugin: export local e declaração opcional. A vigília do ChatGPT pode comparar diretamente a release ativa, usando o conector autorizado.
- Testes do pacote são simulados, sem tráfego real. A execução de APIs pelo pacote ainda precisa ser validada em máquina com rede. O módulo não modifica ou instala componentes remotos.

## Integração ao repositório canônico

1. Revisar em branch específica, nunca diretamente em main.
2. Destino proposto: `agents/cria-multi-ai/sentinel/` (sem modificar o módulo RAG).
3. Executar os testes em Python 3.11 e 3.13 e rodar consulta real de leitura. Revisar segurança e resultados.
4. Corrigir documentação da release privada por uma nova release aprovada, sem alterar os manifests ou a contagem de skills de forma silenciosa.
5. Só então decidir se a vigília existente deve chamar esse fluxo; sem alteração automática de automação, cron ou permissões.

Referências: [workflow existente](https://github.com/ringuemkt-rgb/.agents/blob/main/.github/workflows/cria-multi-ai.yml), [README existente](https://github.com/ringuemkt-rgb/.agents/blob/main/agents/cria-multi-ai/README.md), [avisos globais](https://docs.github.com/en/rest/security-advisories/global-advisories), [Qwen](https://huggingface.co/Qwen/Qwen3.5-4B), [BGE](https://huggingface.co/BAAI/bge-m3).

## Alterações 0.2

- Restringe destinos GitHub ao repositório oficial e avisos públicos; restringe Hugging Face aos dois modelos monitorados.
- Conclusão de job ausente deixa a auditoria parcial, mesmo com passos aprovados.
- Valida a estrutura da linha de base antes de usá-la.
