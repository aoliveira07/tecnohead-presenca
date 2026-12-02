# TecnoHead Presença

App instalável pela loja de Apps do Home Assistant OS para associar sensores
`binary_sensor` a entidades `switch` ou `light`, com atraso e janela diária
independentes por associação. A lógica fica no backend do App e continua
funcionando com o painel fechado. Uma janela como 18:00–05:00 atravessa a
meia-noite; fora dela, aquela associação não acende a saída.

## Desenvolvimento local

```powershell
cd tecnohead-presenca
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r tecnohead_presenca/requirements.txt pytest pytest-asyncio ruff
python -m pytest -q
ruff check tecnohead_presenca/app tests
```

Para executar a interface localmente sem Home Assistant, o App inicia em modo
de diagnóstico e mostra a conexão como indisponível:

```powershell
$env:APP_DATA_DIR = "$PWD\data"
$env:APP_ENFORCE_INGRESS = "false"
$env:APP_PORT = "8099"
$env:PYTHONPATH = "$PWD\tecnohead_presenca"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8099
```

## Instalação no Home Assistant OS

1. Abra **Configurações → Apps → Instalar app → Repositórios**.
2. Adicione `https://github.com/aoliveira07/tecnohead-presenca`.
3. Instale **TecnoHead Presença**, inicie-o e habilite o início automático.
4. Abra **Abrir interface web** pelo Ingress.
5. Na primeira tela, atualize a descoberta, crie a associação e confirme a
   persistência reabrindo o painel e reiniciando o App.

Em cada associação, ative **Usar horário diário** para definir o início e o
término do funcionamento. Desativado significa que a associação pode funcionar
o dia todo.

O App não cria entidades Dingtian nem presume o relé da escada. Ele usa as
entidades que o Home Assistant já publica. Se a entrada física ainda não for um
`binary_sensor`, conclua primeiro a exposição via MQTT/integração Dingtian e
selecione a entidade observada no painel.

## Publicação

Tags `vX.Y.Z` publicam a imagem multi-arquitetura no GHCR e criam uma release.
O `config.yaml` aponta para `ghcr.io/aoliveira07/tecnohead-presenca`.

