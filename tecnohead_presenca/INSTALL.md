# Instalação e comissionamento

## Pré-requisitos

- Home Assistant OS/Supervisor em `amd64` ou `aarch64`.
- Entidades já cadastradas no Home Assistant.
- A entrada física do Dingtian publicada como `binary_sensor`.
- Permissão de administrador para adicionar o repositório e instalar Apps.

## Instalação

Adicione `https://github.com/aoliveira07/tecnohead-presenca` em **Configurações
→ Apps → Instalar app → Repositórios**, instale o App, inicie-o e abra o
Ingress. O cadastro fica no volume persistente `/data`.

## Roteiro físico

1. No painel do App, confira o nome amigável, `entity_id` e estado da entrada.
2. Passe na frente do sensor e confirme **Movimento** e o retorno a **Em
   repouso** no Home Assistant.
3. Confirme que a saída liga sem inversão e que o retorno observado pelo HA
   acompanha o comando enviado.
4. Com atraso de 30 s no App, cronometre o sensor e depois a espera do App.
5. Repita com uma segunda passagem antes do repouso e durante a espera.
6. Registre separadamente o resultado automatizado, o observado no HA e o
   observado na luminária.

