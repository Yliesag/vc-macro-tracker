**Démo en ligne :** https://vc-macro-tracker-c8qjdywke5zqbnfpheepcu.streamlit.app/

> **Sécurité & limites :** les champs affichés dans les cartes sont échappés (`html.escape`) pour limiter les injections HTML. La génération via Gemini dépend des quotas et de la clé API configurée.

# European VC & Macro Weekly Tracker

Application Streamlit en Python croisant indicateurs de marche (CAC 40, S&P 500, Nasdaq, Taux US 10 ans, EUR/USD), suivi de deal flow VC europeen et generation d'une edition hebdomadaire via Gemini.

## Lancement local
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```
