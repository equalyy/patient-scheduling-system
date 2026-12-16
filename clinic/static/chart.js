const chart = document.getElementById('chart');
const active = Number(chart.dataset.index);
const values = JSON.parse(chart.dataset.counts);
const labels = ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
const dateAt = i => {
  const d = new Date(chart.dataset.first);
  d.setUTCDate(d.getUTCDate() + i);
  return d.toISOString().slice(0, 10);
};
new Chart(chart, {
  type: 'bar',
  data: { labels, datasets: [{
    data: values, backgroundColor: labels.map((_, i) => i === active ? '#163300' : '#9fe870'),
    borderRadius: 8, borderSkipped: false, maxBarThickness: 18, barPercentage: .83,
    minBarLength: 3, hoverBackgroundColor: '#39741a'
  }]},
  options: {
    maintainAspectRatio: false, animation: false,
    onClick(_, items) {
      if (items.length) location.assign(chart.dataset.url + '&date=' + dateAt(items[0].index));
    },
    interaction: {intersect: false, mode: 'index'},
    plugins: {
      legend: {display: false},
      tooltip: {displayColors:false, callbacks: {
        title: items => dateAt(items[0].dataIndex).split('-').reverse().join('.'),
        label: item => 'Записей: ' + item.raw
      }}
    },
    scales: {
      x: {border:{display:false}, grid:{display:false},
          ticks:{font:{family:'Inter, sans-serif',size:11,weight:500}, padding:6, autoSkip:false,
                 maxRotation:0, color: ctx => ctx.index === active ? '#0e0f0c' : '#646960'}},
      y: {display:false, beginAtZero:true, max:Math.max(...values,1)}
    }
  }
});
