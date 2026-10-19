package org.surakshasetu.app.ui

import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.surakshasetu.app.R

/**
 * Shows the view model's one-off events (UiEvent) in [host]: 4 s, errors 6 s with "Retry" when the
 * event has one. Each screen has its own host; an event is shown once and never again.
 */
@Composable
fun EventSnackbars(vm: MainViewModel, host: SnackbarHostState) {
    val retry = LocalContext.current.getString(R.string.retry)
    LaunchedEffect(host) {
        vm.events.collect { e ->
            launch {
                val r = host.showSnackbar(e.text, actionLabel = if (e.retry != null) retry else null,
                    withDismissAction = false, duration = SnackbarDuration.Indefinite)
                if (r == SnackbarResult.ActionPerformed) e.retry?.invoke()
            }
            delay(if (e.error) 6_000 else 4_000)
            host.currentSnackbarData?.dismiss()
        }
    }
}
