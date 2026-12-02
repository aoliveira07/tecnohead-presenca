# TecnoHead Presença

## O que o App faz

Cada linha representa uma associação independente entre uma entrada digital do
Home Assistant (`binary_sensor`) e uma saída (`switch` ou `light`). O motor
escuta as transições de estado pela API WebSocket do Core e envia comandos
explícitos `turn_on` e `turn_off` pelo mesmo canal autenticado.

O App mede somente o atraso configurado nele. Se um sensor físico permanece
ativo por 30 segundos, um atraso de 30 segundos no App faz a saída apagar cerca
de 60 segundos após a primeira passagem.

## Regras importantes

- `on` liga imediatamente a saída e cancela o desligamento pendente.
- Eventos repetidos com o mesmo estado não renovam o prazo.
- `off` inicia o prazo daquela associação; zero desliga imediatamente.
- Estados `unknown` e `unavailable` não iniciam contagem de ausência e mantêm a
  saída segura até o estado voltar a ser confirmado.
- Saídas compartilhadas são decididas sob um bloqueio por entidade. Uma saída
  só desliga quando nenhuma associação habilitada está ativa, aguardando prazo
  ou indisponível.
- Ao editar, pausar ou excluir, tarefas antigas são canceladas e as saídas
  afetadas são recalculadas.

## Configuração recomendada

1. Atualize a descoberta no painel.
2. Crie uma linha para cada par entrada → saída.
3. Use o mesmo sensor em duas linhas se ele deve acionar duas saídas.
4. Use a mesma saída em duas linhas se sensores diferentes devem mantê-la
   ligada em conjunto.
5. Não cadastre novamente o mesmo par.

## Teste de bancada

Com entidades de teste isoladas no HA, valide: uma passagem; segunda passagem
durante o estado ativo; segunda passagem durante a espera; duas saídas com
atrasos diferentes; dois sensores na mesma saída; atraso zero; pausa/edição;
indisponibilidade; e reinício do App. No circuito físico, confirme primeiro o
`binary_sensor` e o relé autorizado. Não adivinhe o canal Dingtian da escada.

