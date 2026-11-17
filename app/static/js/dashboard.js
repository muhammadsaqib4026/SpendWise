/**
 * SpendWise — Dashboard Interactive Visualizations
 *
 * Implements:
 *   1. Six-Month Income vs Expense Trend (Grouped Bar Chart)
 *   2. Monthly Category Expense Breakdown (Doughnut Chart)
 *
 * Architectural & Security Principles:
 *   - Parses data exclusively from <script id="dashboard-chart-data" type="application/json">.
 *   - Zero use of eval or inline JavaScript string interpolation.
 *   - Gracefully handles empty datasets and inactive months.
 *   - Formats currency tooltips according to the application's standard '$' convention.
 */
document.addEventListener('DOMContentLoaded', function () {
    const dataElement = document.getElementById('dashboard-chart-data');
    if (!dataElement) {
        return;
    }

    let chartData;
    try {
        chartData = JSON.parse(dataElement.textContent);
    } catch (err) {
        console.error('Failed to parse dashboard chart data:', err);
        return;
    }

    if (typeof window.Chart === 'undefined') {
        console.warn('Chart.js is not loaded; dashboard charts cannot be initialized.');
        return;
    }

    /**
     * Currency formatter helper for tooltips and axes.
     */
    function formatCurrency(amount) {
        const num = Number(amount) || 0;
        return '$' + num.toLocaleString('en-US', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        });
    }

    // -------------------------------------------------------------------------
    // 1. Income vs Expense Trend (Grouped Bar Chart)
    // -------------------------------------------------------------------------
    const trendCanvas = document.getElementById('trendChart');
    if (trendCanvas && chartData.trend) {
        const ctxTrend = trendCanvas.getContext('2d');
        new window.Chart(ctxTrend, {
            type: 'bar',
            data: {
                labels: chartData.trend.labels || [],
                datasets: [
                    {
                        label: 'Income',
                        data: chartData.trend.income || [],
                        backgroundColor: 'rgba(16, 185, 129, 0.85)', // SpendWise success green
                        borderColor: '#059669',
                        borderWidth: 1,
                        borderRadius: 4,
                        barPercentage: 0.7,
                        categoryPercentage: 0.6
                    },
                    {
                        label: 'Expenses',
                        data: chartData.trend.expense || [],
                        backgroundColor: 'rgba(239, 68, 68, 0.85)', // SpendWise danger red
                        borderColor: '#dc2626',
                        borderWidth: 1,
                        borderRadius: 4,
                        barPercentage: 0.7,
                        categoryPercentage: 0.6
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {
                    mode: 'index',
                    intersect: false
                },
                plugins: {
                    legend: {
                        position: 'top',
                        align: 'end',
                        labels: {
                            boxWidth: 12,
                            boxHeight: 12,
                            usePointStyle: true,
                            pointStyle: 'circle',
                            padding: 16,
                            font: {
                                size: 12,
                                weight: '500'
                            }
                        }
                    },
                    tooltip: {
                        backgroundColor: '#0f172a',
                        titleColor: '#ffffff',
                        bodyColor: '#e2e8f0',
                        padding: 10,
                        cornerRadius: 6,
                        callbacks: {
                            label: function (context) {
                                const datasetLabel = context.dataset.label || '';
                                const value = formatCurrency(context.parsed.y);
                                return ' ' + datasetLabel + ': ' + value;
                            }
                        }
                    }
                },
                scales: {
                    x: {
                        grid: {
                            display: false
                        },
                        ticks: {
                            font: {
                                size: 12,
                                weight: '500'
                            },
                            color: '#64748b'
                        }
                    },
                    y: {
                        beginAtZero: true,
                        grid: {
                            color: '#f1f5f9'
                        },
                        ticks: {
                            font: {
                                size: 11
                            },
                            color: '#64748b',
                            callback: function (value) {
                                return formatCurrency(value);
                            }
                        }
                    }
                }
            }
        });
    }

    // -------------------------------------------------------------------------
    // 2. Category Expense Breakdown (Doughnut Chart)
    // -------------------------------------------------------------------------
    const categoryCanvas = document.getElementById('categoryChart');
    if (categoryCanvas && chartData.has_expenses && chartData.categories && chartData.categories.labels.length > 0) {
        const ctxCategory = categoryCanvas.getContext('2d');

        // Accessible, high-contrast palette
        const palette = [
            '#2563eb', // primary blue
            '#10b981', // emerald
            '#f59e0b', // amber
            '#ef4444', // red
            '#8b5cf6', // violet
            '#06b6d4', // cyan
            '#ec4899', // pink
            '#64748b'  // slate
        ];

        new window.Chart(ctxCategory, {
            type: 'doughnut',
            data: {
                labels: chartData.categories.labels,
                datasets: [
                    {
                        data: chartData.categories.amounts,
                        backgroundColor: palette.slice(0, chartData.categories.labels.length),
                        borderColor: '#ffffff',
                        borderWidth: 2,
                        hoverOffset: 6
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '65%',
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: {
                            boxWidth: 12,
                            boxHeight: 12,
                            usePointStyle: true,
                            pointStyle: 'circle',
                            padding: 12,
                            font: {
                                size: 12,
                                weight: '500'
                            }
                        }
                    },
                    tooltip: {
                        backgroundColor: '#0f172a',
                        titleColor: '#ffffff',
                        bodyColor: '#e2e8f0',
                        padding: 10,
                        cornerRadius: 6,
                        callbacks: {
                            label: function (context) {
                                const label = context.label || '';
                                const value = formatCurrency(context.parsed);
                                const percentage = chartData.categories.percentages[context.dataIndex] || '0.0';
                                return ' ' + label + ': ' + value + ' (' + percentage + '%)';
                            }
                        }
                    }
                }
            }
        });
    }
});
