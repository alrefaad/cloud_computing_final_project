import pandas as pd
from pathlib import Path
import plotly.express as px
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from data_utils import filterTransactions

def downloadWeather():
    import requests

    regions = {
        'EAST': (40.71, -74.01),
        'WEST': (34.05, -118.24),
        'SOUTH': (33.75, -84.39),
        'CENTRAL': (41.88, -87.63)
    }

    frames = []

    for region, (lat, lon) in regions.items():
        response = requests.get(
            'https://archive-api.open-meteo.com/v1/archive',
            params={
                'latitude': lat,
                'longitude': lon,
                'start_date': '2018-08-25',
                'end_date': '2019-12-31',
                'daily': 'temperature_2m_mean,precipitation_sum',
                'temperature_unit': 'fahrenheit',
                'timezone': 'auto'
            },
            timeout=60
        )

        response.raise_for_status()
        weather = pd.DataFrame(response.json()['daily'])
        weather['STORE_REGION'] = region
        frames.append(weather)

    weather = pd.concat(frames, ignore_index=True)

    weather = weather.rename(columns={
        'time': 'PURCHASE_DATE',
        'temperature_2m_mean': 'TEMPERATURE',
        'precipitation_sum': 'PRECIPITATION'
    })

    weather['PURCHASE_DATE'] = pd.to_datetime(weather['PURCHASE_DATE'])
    weather = filterTransactions(weather)

    weather.to_csv(Path(__file__).parent / 'weather.csv', index=False)

def getForecast(df, includeCharts=True):
    weather = pd.read_csv(Path(__file__).parent / 'weather.csv', parse_dates=['PURCHASE_DATE'])
    
    daily = df[['PURCHASE_DATE', 'STORE_REGION']].drop_duplicates()

    sales = df[df['COMMODITY'] == 'BEVERAGE - NON WATER']
    sales = sales.groupby(['PURCHASE_DATE', 'STORE_REGION'])['UNITS'].sum().reset_index()

    daily = daily.merge(sales, how='left', on=['PURCHASE_DATE', 'STORE_REGION'])
    daily['UNITS'] = daily['UNITS'].fillna(0)

    daily = daily.merge(weather, on=['PURCHASE_DATE', 'STORE_REGION'])

    daily['YEAR'] = daily['PURCHASE_DATE'].dt.year
    daily['MONTH'] = daily['PURCHASE_DATE'].dt.month
    daily['DAY_OF_WEEK'] = daily['PURCHASE_DATE'].dt.dayofweek

    temperatureCorrelation = daily['TEMPERATURE'].corr(daily['UNITS'])
    precipitationCorrelation = daily['PRECIPITATION'].corr(daily['UNITS'])

    regions = pd.get_dummies(daily['STORE_REGION'])
    baseline = pd.concat([daily[['MONTH', 'DAY_OF_WEEK']], regions], axis=1)
    features = pd.concat([baseline, daily[['TEMPERATURE', 'PRECIPITATION']]], axis=1)

    train = daily['YEAR'] == 2018
    test = daily['YEAR'] == 2019
    if not train.any() or not test.any():
        raise ValueError('Weather-matched transactions are required in 2018 and 2019.')

    baselineModel = LinearRegression().fit(baseline[train], daily.loc[train, 'UNITS'])
    baselinePredictions = baselineModel.predict(baseline[test]).clip(min=0)

    model = LinearRegression().fit(features[train], daily.loc[train, 'UNITS'])
    predictions = model.predict(features[test]).clip(min=0)

    baselineMAE = mean_absolute_error(daily.loc[test, 'UNITS'], baselinePredictions)
    weatherMAE = mean_absolute_error(daily.loc[test, 'UNITS'], predictions)

    results = daily[test].copy()
    results['Predicted'] = predictions

    results = results.groupby('PURCHASE_DATE')[['UNITS', 'Predicted']].sum().reset_index()
    results = results.rename(columns={'UNITS': 'Actual'})

    results['PURCHASE_DATE'] = results['PURCHASE_DATE'].dt.strftime('%b %d')
    context = {
        'temperatureCorrelation': temperatureCorrelation,
        'precipitationCorrelation': precipitationCorrelation,
        'baselineMAE': baselineMAE,
        'weatherMAE': weatherMAE,
        'dailyResults': results.to_dict('records'),
    }
    if not includeCharts:
        return context

    weatherChart = px.scatter(
        daily, x='TEMPERATURE', y='UNITS', color='STORE_REGION',
        title='Temperature vs. Beverage Demand',
        labels={'TEMPERATURE': 'Temperature (°F)', 'UNITS': 'Units sold',
                'STORE_REGION': 'Region'}
    )

    
    forecastChart = px.line(
        results, x='PURCHASE_DATE', y=['Actual', 'Predicted'],
        title='Actual vs. Predicted Beverage Demand (2019)',
        labels={'PURCHASE_DATE': 'Date', 'value': 'Units sold', 'variable': 'Demand'}
    )

    forecastChart.update_xaxes(type='category')

    return {
        **context,
        'weatherChart': weatherChart.to_html(full_html=False, include_plotlyjs='cdn'),
        'forecastChart': forecastChart.to_html(full_html=False, include_plotlyjs=False)
    }

if __name__ == '__main__':
    downloadWeather()