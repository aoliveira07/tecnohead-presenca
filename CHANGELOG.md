# Changelog

## [0.2.1] - 2026-12-02

- Corrige a identificação visual do estado “Fora do horário” no painel.

## [0.2.0] - 2026-12-02

- Adiciona janela diária individual por associação, com horários que podem atravessar a meia-noite.
- Impede novas ativações fora da janela e desliga a saída quando o período termina, respeitando associações compartilhadas.
- Exibe a janela e o estado “Fora do horário” no painel do App.
- Migra configurações existentes mantendo o funcionamento do dia todo por padrão.

## [0.1.1] - 2026-12-02

- Corrige a dependência do `TestClient` no runner atual do GitHub Actions.
- Mantém o pacote da release alinhado ao metadata do App.

## [0.1.0] - 2026-12-02

- Primeira versão do App TecnoHead Presença.
- Associações independentes entrada → saída com atraso inteiro não negativo.
- Controle de `switch` e `light` por WebSocket autenticado do Home Assistant.
- Interface Ingress em português e persistência em `/data`.

