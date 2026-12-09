// Canvas: revenueChart
const revenueCanvas = document.getElementById('revenueChart');
if (revenueCanvas) {
  new Chart(revenueCanvas, {
    type: 'bar',
    data: {
      labels: ['North', 'South', 'East', 'West'],
      datasets: [{ label: 'Revenue', data: [42, 31, 27, 19], backgroundColor: '#1b3139', borderRadius: 6 }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true } }
    }
  });
}

// Canvas: marginChart
const marginCanvas = document.getElementById('marginChart');
if (marginCanvas) {
  new Chart(marginCanvas, {
    type: 'line',
    data: {
      labels: ['North', 'South', 'East', 'West'],
      datasets: [{ label: 'Margin', data: [18, 14, 21, 12], borderColor: '#15846e', tension: 0.3 }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true } }
    }
  });
}
