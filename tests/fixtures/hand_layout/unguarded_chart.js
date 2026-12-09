// Canvas: x
new Chart(document.getElementById('x').getContext('2d'), {
  type: 'line',
  data: {
    labels: ['W1', 'W2', 'W3', 'W4', 'W5', 'W6', 'W7', 'W8', 'W9', 'W10', 'W11', 'W12'],
    datasets: [{ label: 'Weekly active users (k)', data: [21, 23, 24, 27, 29, 30, 33, 35, 37, 39, 41, 43], borderColor: '#ff3621', tension: 0.3 }]
  },
  options: {
    responsive: true,
    maintainAspectRatio: false,
    plugins: { legend: { display: false } },
    scales: { y: { beginAtZero: true } }
  }
});
