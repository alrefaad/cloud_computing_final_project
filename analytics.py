import pandas as pd
import plotly.express as px
from itertools import combinations
from collections import Counter

def getDashboard(df, filters=None, includeCharts=True):
    filters = filters or {}
    years = sorted(df['YEAR'].unique())
    regions = sorted(df['STORE_REGION'].unique())

    if filters.get('year'):
        df = df[df['YEAR'] == int(filters['year'])]

    if filters.get('region'):
        df = df[df['STORE_REGION'] == filters['region']]

    if filters.get('month'):
        df = df[df['PURCHASE_DATE'].dt.month == int(filters['month'])]
    if filters.get('department'):
        df = df[df['DEPARTMENT'] == filters['department']]

    spend = df['SPEND'].sum()
    baskets = df['BASKET_NUM'].nunique()
    households = df['HSHD_NUM'].nunique()
    averageBasket = spend / baskets if baskets else 0

    monthly = df.groupby(df['PURCHASE_DATE'].dt.strftime('%Y-%m'))['SPEND'].sum().reset_index()
    commodities = df.groupby('COMMODITY')['SPEND'].sum().nlargest(10).reset_index()

    context = {
        'years': years,
        'regions': regions,
        'filters': filters,
        'spend': spend,
        'baskets': baskets,
        'households': households,
        'averageBasket': averageBasket,
        'monthly': monthly.to_dict('records'),
        'commodities': commodities.to_dict('records'),
    }
    if not includeCharts:
        return context

    spendingChart = px.bar(
        monthly, x='PURCHASE_DATE', y='SPEND',
        title='Monthly Spending',
        labels={'PURCHASE_DATE': 'Month', 'SPEND': 'Spending ($)'}
    )
    
    spendingChart.update_xaxes(type='category')

    commodityChart = px.bar(
        commodities, x='COMMODITY', y='SPEND',
        title='Top 10 Commodities',
        labels={'COMMODITY': 'Commodity', 'SPEND': 'Spending ($)'}
    )

    return {
        **context,
        'spendingChart': spendingChart.to_html(full_html=False, include_plotlyjs='cdn'),
        'commodityChart': commodityChart.to_html(full_html=False, include_plotlyjs=False)
    }


def getBasketAnalysis(df):
    baskets = df[df['UNITS'] > 0].groupby('BASKET_NUM')['COMMODITY'].apply(lambda values: set(values.dropna()))

    counts = Counter()
    pairs = Counter()
    total = len(baskets)

    for basket in baskets:
        counts.update(basket)
        pairs.update(combinations(sorted(basket), 2))

    rules = []

    for (a, b), count in pairs.items():
        support = count / total
        lift = count * total / (counts[a] * counts[b])

        if support >= 0.01 and lift > 1:
            rules.append({
                'a': a,
                'b': b,
                'count': count,
                'support': support * 100,
                'confidence': count / counts[a] * 100,
                'lift': lift
            })

    rules = sorted(rules, key=lambda rule: rule['lift'], reverse=True)[:10]

    return {'rules': rules}

def getChurnAnalysis(df, includeChart=True):
    df = df[df['YEAR'].isin([2018, 2019])]
    spending = df.groupby(['HSHD_NUM', 'YEAR'])['SPEND'].sum().unstack(fill_value=0)
    baskets = df.groupby(['HSHD_NUM', 'YEAR'])['BASKET_NUM'].nunique().unstack(fill_value=0)

    results = []

    for household in spending.index:
        oldSpend = spending.loc[household, 2018]
        newSpend = spending.loc[household, 2019]
        oldBaskets = baskets.loc[household, 2018]
        newBaskets = baskets.loc[household, 2019]

        if oldBaskets == 0:
            risk = 'Insufficient history'
        elif newBaskets == 0:
            risk = 'High'
        elif newSpend <= oldSpend * 0.7 or newBaskets <= oldBaskets * 0.7:
            risk = 'Medium'
        else:
            risk = 'Low'

        results.append({
            'household': household,
            'oldSpend': oldSpend,
            'newSpend': newSpend,
            'oldBaskets': oldBaskets,
            'newBaskets': newBaskets,
            'risk': risk
        })

    risks = pd.DataFrame(results)
    counts = risks['risk'].value_counts()

    atRisk = risks[risks['risk'].isin(['High', 'Medium'])].sort_values('risk')

    context = {
        'households': len(risks),
        'high': counts.get('High', 0),
        'medium': counts.get('Medium', 0),
        'low': counts.get('Low', 0),
        'insufficient': counts.get('Insufficient history', 0),
        'atRisk': atRisk.to_dict('records'),
    }
    if includeChart:
        chart = px.bar(
            x=counts.index, y=counts.values,
            title='Households by Churn Risk',
            labels={'x': 'Risk level', 'y': 'Households'}
        )
        context['chart'] = chart.to_html(full_html=False, include_plotlyjs='cdn')
    return context